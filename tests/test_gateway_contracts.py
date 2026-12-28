"""CPU-only end-to-end and fault-injection coverage for the manual gateway."""

import contextlib
import json
import os
import secrets
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.auth import scoped_url
from app.config import settings
from app.core import model_cache, mountinfo
from app.core.model_cache import ModelDiskSyncManager
from app.core.task_manager import TaskManager, request_resources
from app.core.vram_manager import VRAMManager, vram_manager
from app.errors import GatewayError
from app.main import app
from app.workers import disk_transfer as transfer


def wait_for(fn, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = fn()
        if result:
            return result
        time.sleep(0.02)
    raise AssertionError("timed out")


class DiskTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.src = self.root / "source"
        self.src.mkdir()
        for name, data in (("config.json", b"{}"), ("model.safetensors", b"original")):
            (self.src / name).write_bytes(data)
        self.mid = "hy_mt3"
        self.cache = self.root / "ssd"
        self.manager = ModelDiskSyncManager()
        stack = self.enterContext(contextlib.ExitStack())
        stack.enter_context(patch.dict(os.environ, {"AI_STUDIO_LOCAL_CACHE_DIR": str(self.cache)}))
        stack.enter_context(
            patch.dict(
                settings.model_specs, {self.mid: replace(settings.model_specs[self.mid], directory=self.src)}
            )
        )
        stack.enter_context(
            patch.object(vram_manager, "probe_model_state", return_value={"in_vram": False, "in_ram": False})
        )
        stack.enter_context(patch.object(model_cache, "_MIN_FREE_RESERVE_BYTES", 0))

    def sync(self):
        self.manager.start_sync(self.mid)
        wait_for(lambda: self.manager.get_sync_state(self.mid)["status"] != "running")
        return self.manager.get_sync_state(self.mid)

    def test_snapshot_publication_replacement_and_offline_ssd(self):
        state = self.sync()
        self.assertEqual(state["status"], "succeeded", state)
        original = self.manager.resolve_local_model_dir(self.mid)
        self.assertEqual((original / "model.safetensors").read_bytes(), b"original")
        state = self.sync()
        self.assertEqual(state["received_bytes"], 0, state)
        self.assertTrue(self.manager.check_local_disk_status(self.mid)["local_disk_ready"])
        (self.src / "model.safetensors").write_bytes(b"replaced")
        self.assertEqual(self.sync()["status"], "succeeded")
        self.src.rename(self.root / "offline")
        self.assertEqual(
            (self.manager.resolve_local_model_dir(self.mid) / "model.safetensors").read_bytes(), b"replaced"
        )
        (original / "model.safetensors").write_bytes(b"tampered")
        with self.assertRaisesRegex(GatewayError, "SSD"):
            self.manager.resolve_local_model_dir(self.mid)

    def test_leases_clear_and_stale_operation(self):
        state = self.sync()
        with self.manager.hold(self.mid):
            for action in (self.manager.start_sync, self.manager.clear_local_cache):
                with self.assertRaises(GatewayError) as err:
                    action(self.mid)
                self.assertEqual(err.exception.code, "disk_cache_busy")
        with self.assertRaises(GatewayError):
            self.manager.clear_local_cache(self.mid, "old")
        self.manager.clear_local_cache(self.mid, state["op_id"])
        self.assertEqual((self.src / "model.safetensors").read_bytes(), b"original")
        self.assertFalse(self.manager.check_local_disk_status(self.mid)["local_disk_ready"])

    def test_missing_shard_never_publishes(self):
        (self.src / "model.safetensors.index.json").write_text('{"weight_map":{"a":"missing.safetensors"}}')
        self.assertEqual(self.sync()["status"], "failed")
        with self.assertRaises(GatewayError):
            self.manager.resolve_local_model_dir(self.mid)

    def transfer_fixture(self):
        stage = self.cache / (".gateway-transfer-" + self.mid)
        stage.mkdir(parents=True, exist_ok=True)
        return dict(
            stage=str(stage),
            model=self.mid,
            required=["config.json"],
            local=str(self.cache / self.mid),
            streams=1,
            selected=None,
        )

    def interrupt_after_one_block(self, cfg):
        def stop(row):
            if row.get("received_bytes"):
                raise RuntimeError("interrupted")

        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            transfer.transfer(cfg, self.src, stop, lambda _: None)

    def test_overlay_publication_failure_reuses_receipts_after_restart(self):
        cfg = self.transfer_fixture()
        local, stage = Path(cfg["local"]), Path(cfg["stage"])
        (self.src / "tokenizer").mkdir()
        (self.src / "tokenizer" / "vocab.txt").write_bytes(b"model vocabulary")

        def old_mount_check(path):
            return path.is_relative_to(local) and path.is_file()

        with (
            patch.object(mountinfo, "read_mounts", return_value=None),
            patch.object(Path, "is_mount", old_mount_check),
            self.assertRaisesRegex(ValueError, "挂载点"),
        ):
            transfer.transfer(cfg, self.src, lambda _: None, lambda _: None)
        self.assertTrue((local / "model.safetensors.part.meta").is_file())
        self.assertFalse((stage / transfer.MANIFEST).exists())
        transfer.atomic_json(stage / "progress.json", {"progress_pct": 99.9})
        (self.cache / ".gateway.lock").touch()

        mounts = {self.root: ("0:47", Path("/"), "overlay")}
        with (
            patch.object(mountinfo, "read_mounts", return_value=mounts),
            patch.object(Path, "is_mount", return_value=True),
            self.manager.exclusive_runtime(),
        ):
            self.manager.recover()
            state = self.sync()
            self.assertEqual((state["status"], state["received_bytes"]), ("succeeded", 0), state)
            self.assertEqual(self.manager.resolve_local_model_dir(self.mid), local)
            self.assertEqual((local / "model.safetensors").read_bytes(), b"original")
            self.manager.clear_local_cache(self.mid, state["op_id"])
        self.assertFalse(local.exists())

    def test_file_and_directory_bind_mounts_block_scan_and_clear(self):
        local = self.cache / self.mid
        folder = local / "mounted folder"
        folder.mkdir(parents=True)
        payload = folder / "weights.bin"
        payload.write_bytes(b"retained")
        for point in (folder, payload):
            mounts = {point: ("0:47", Path("/source"), "ext4")}
            with (
                self.subTest(point=point),
                patch.object(mountinfo, "read_mounts", return_value=mounts),
                patch.object(Path, "is_mount", return_value=False),
            ):
                with self.assertRaisesRegex(ValueError, "挂载点"):
                    list(transfer.walk_files(local))
                with self.assertRaisesRegex(ValueError, "挂载点"):
                    transfer.inventory(local, [payload.relative_to(local).as_posix()])
                with self.assertRaises(GatewayError) as err:
                    model_cache._remove(self.cache, self.mid)
                self.assertEqual(err.exception.code, "unsafe_cache_root")
                self.assertEqual(payload.read_bytes(), b"retained")

    def test_selected_drive_files_allow_source_mount_and_ignore_unselected_subtrees(self):
        mounts = {
            self.src: ("0:58", Path("/"), "fuse.drive"),
            self.src / "unselected": ("0:47", Path("/other"), "ext4"),
        }
        with patch.object(mountinfo, "read_mounts", return_value=mounts) as read_mounts:
            files = transfer.inventory(self.src, ["config.json", "model.safetensors"])
        self.assertEqual(set(files), {"config.json", "model.safetensors"})
        read_mounts.assert_called_once()

    def test_symlinked_directory_is_blocked_before_scan_and_clear(self):
        local = self.cache / self.mid
        local.mkdir(parents=True)
        try:
            (local / "linked").symlink_to(self.src, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows 未授予创建符号链接权限")
            raise
        with patch.object(mountinfo, "read_mounts", return_value={}):
            with self.assertRaisesRegex(ValueError, "软链接"):
                list(transfer.walk_files(local))
            with self.assertRaisesRegex(GatewayError, "链接"):
                model_cache._remove(self.cache, self.mid)
        self.assertEqual((self.src / "model.safetensors").read_bytes(), b"original")

    def test_read_mountinfo_preserves_escaped_paths_and_bind_roots(self):
        table = self.root / "mountinfo"
        table.write_bytes(
            b"47 1 0:47 / / rw - overlay overlay rw\n"
            rb"59 47 0:47 /source\040dir /content/model\040cache/weights\0111 rw shared:3 - ext4 /dev/sda1 rw"
            b"\n"
        )
        with patch.object(mountinfo, "_MOUNTINFO", table), patch.object(mountinfo.sys, "platform", "linux"):
            mounts = mountinfo.read_mounts()
            self.assertEqual(
                mounts[Path("/content/model cache/weights\t1")], ("0:47", Path("/source dir"), "ext4")
            )
            table.unlink()
            with self.assertRaises(FileNotFoundError):
                mountinfo.read_mounts()

    def test_non_linux_uses_native_mount_check(self):
        with patch.object(mountinfo.sys, "platform", "darwin"), patch.object(Path, "is_mount", return_value=True):
            self.assertIsNone(mountinfo.read_mounts())
            with self.assertRaisesRegex(ValueError, "挂载点"):
                list(transfer.walk_files(self.src))

    def test_durable_offset_resumes_without_scanning_source_payload_or_copying_finished_files(self):
        cfg = self.transfer_fixture()
        local = Path(cfg["local"])
        with patch.object(transfer, "CHUNK", 3):
            self.interrupt_after_one_block(cfg)
            self.assertFalse(self.manager.check_local_disk_status(self.mid)["local_disk_ready"])
            part = local / "model.safetensors.part"
            self.assertEqual(part.read_bytes(), b"ori")
            with part.open("ab") as fh:
                fh.write(b"uncommitted")
            rows = []
            transfer.transfer(cfg, self.src, rows.append, lambda _: None)
        self.assertEqual(next(r["committed_bytes"] for r in rows if r["phase"] == "传输"), 3)
        self.assertEqual(rows[-1]["received_bytes"], rows[-1]["total_bytes"] - 3)
        self.assertEqual((local / "model.safetensors").read_bytes(), b"original")
        self.assertFalse((local / ".manifest.json").exists())
        state = self.sync()
        self.assertEqual((state["status"], state["received_bytes"]), ("succeeded", 0))
        self.assertEqual(len(list(local.glob("*.part*"))), 0)
        manifest = json.loads((local / ".manifest.json").read_bytes())
        self.assertEqual(
            manifest["files"]["model.safetensors"]["mtime_ns"],
            (self.src / "model.safetensors").stat().st_mtime_ns,
        )

    def test_stop_event_flushes_worker_checkpoint_across_pool(self):
        cfg = self.transfer_fixture()
        cfg["streams"] = 2
        local = Path(cfg["local"])
        with patch.object(transfer, "CHUNK", 3):
            def on_emit(row):
                if row.get("received_bytes"):
                    transfer._STOP_EVENT.set()

            try:
                with self.assertRaises(InterruptedError):
                    transfer.transfer(cfg, self.src, on_emit, lambda _: None)
            finally:
                transfer._STOP_EVENT.clear()
        self.assertTrue((local / "model.safetensors.part").is_file())
        self.assertEqual(transfer.read_json(local / "model.safetensors.part.meta").get("offset"), 3)

    def test_changed_source_or_corrupt_part_restarts_at_zero(self):
        cfg = self.transfer_fixture()
        with patch.object(transfer, "CHUNK", 3):
            self.interrupt_after_one_block(cfg)
            part = Path(cfg["local"]) / "model.safetensors.part"
            part.write_bytes(b"BAD")
            self.interrupt_after_one_block(cfg)
            self.assertEqual(part.read_bytes(), b"ori")
            src = self.src / "model.safetensors"
            src.write_bytes(b"replaced")
            os.utime(src, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 2_000_000_000))
            rows = []
            transfer.transfer(cfg, self.src, rows.append, lambda _: None)
            self.assertEqual(next(r["committed_bytes"] for r in rows if r["phase"] == "传输"), 0)
            self.assertEqual((Path(cfg["local"]) / src.name).read_bytes(), b"replaced")

    def test_offline_upgrade_of_published_snapshot_and_interrupted_update(self):
        self.assertEqual(self.sync()["status"], "succeeded")
        local = self.manager.resolve_local_model_dir(self.mid)
        manifest = local / transfer.MANIFEST
        data = json.loads(manifest.read_bytes())
        data["format"] = 1
        for name, item in data["files"].items():
            item.pop("mtime_ns")
            item["version"] = transfer.fingerprint(self.src / name)
        manifest.unlink()
        transfer.atomic_json(local / transfer.LEGACY_MANIFEST, data)
        self.src.rename(self.root / "unmounted")
        self.manager.recover()
        self.assertEqual(self.manager.resolve_local_model_dir(self.mid), local)
        self.assertTrue(manifest.is_file())
        self.transfer_fixture()
        self.manager.recover()
        self.assertFalse(self.manager.check_local_disk_status(self.mid)["local_disk_ready"])

    def test_recover_commit_after_manifest_rename_with_drive_unmounted(self):
        state = self.sync()
        cfg = self.transfer_fixture()
        stage = Path(cfg["stage"])
        self.src.rename(self.root / "unmounted")
        transfer.atomic_json(stage / "operation.json", {"op_id": state["op_id"]})
        restarted = ModelDiskSyncManager()
        restarted.recover()
        self.assertTrue(restarted.check_local_disk_status(self.mid)["local_disk_ready"])
        self.assertEqual(restarted.get_sync_state(self.mid)["status"], "succeeded")
        self.assertFalse(stage.exists())

    def test_legacy_partial_survives_source_failure_until_successful_new_publication(self):
        stage = Path(self.transfer_fixture()["stage"])
        payload = stage / "payload"
        payload.mkdir()
        old = payload / "model.safetensors"
        old.write_bytes(b"v1 partial")
        offline = self.root / "offline"
        self.src.rename(offline)
        self.assertEqual(self.sync()["status"], "failed")
        self.assertEqual(old.read_bytes(), b"v1 partial")
        offline.rename(self.src)
        self.assertEqual(self.sync()["status"], "succeeded")
        self.assertFalse(stage.exists())

    def test_single_runtime_owns_cache(self):
        with self.manager.exclusive_runtime():
            with self.assertRaisesRegex(RuntimeError, "另一个"):
                with ModelDiskSyncManager().exclusive_runtime():
                    pass
        with ModelDiskSyncManager().exclusive_runtime():
            pass


class Resources(unittest.TestCase):
    def setUp(self):
        self.m = VRAMManager()
        self.locations = {"hy_mt3": "unloaded", "qwen3_asr": "vram", "qwen3_aligner": "ram"}
        self.calls = []
        for mid in self.locations:

            def move(target, model=mid):
                self.calls.append((model, target))
                self.locations[model] = target

            self.m.register_model(
                mid,
                lambda f=move: f("vram"),
                lambda f=move: f("unloaded"),
                lambda f=move: f("ram"),
                lambda f=move: f("unloaded"),
                lambda model=mid: self.probe(model),
            )
        self.enterContext(patch.object(self.m, "_ensure_local_disk_ready"))
        self.enterContext(patch.object(self.m, "_capacity"))

    def probe(self, mid):
        loc = self.locations[mid]
        if loc == "error":
            raise TimeoutError("probe timeout")
        return dict(in_ram=loc == "ram", in_vram=loc == "vram", device_detail=loc)

    def test_steps_dependency_and_neighbours(self):
        with self.assertRaises(GatewayError) as err:
            self.m.preload("hy_mt3")
        self.assertEqual(err.exception.code, "ram_required")
        for _ in range(2):
            self.m.preload_ram("hy_mt3")
            self.m.preload("hy_mt3")
            self.m.unload("hy_mt3")
        self.assertEqual(self.locations["hy_mt3"], "ram")
        self.assertEqual(self.locations["qwen3_asr"], "vram")
        self.assertEqual(self.m.require_ready("qwen3_asr"), ["qwen3_asr"])
        with self.assertRaises(GatewayError) as err:
            self.m.require_ready("qwen3_asr", {"response_format": "vtt"})
        self.assertEqual(err.exception.code, "dependency_not_ready")
        self.m.preload("qwen3_aligner")
        self.assertEqual(len(self.m.require_ready("qwen3_asr", {"with_timestamps": True})), 2)
        self.m.unload_ram("hy_mt3")
        self.assertEqual(self.locations["hy_mt3"], "unloaded")

    def test_failed_migration_and_failed_rollback_are_honest(self):
        self.m.preload_ram("hy_mt3")

        def fail():
            self.locations["hy_mt3"] = "error"
            raise MemoryError("allocation failed")

        self.m._loaders["hy_mt3"] = fail
        self.m._ram_loaders["hy_mt3"] = lambda: (_ for _ in ()).throw(RuntimeError("rollback failed"))
        with self.assertRaises(GatewayError) as err:
            self.m.preload("hy_mt3")
        self.assertEqual(err.exception.code, "out_of_memory")
        self.assertEqual(err.exception.details["observed"]["evidence_status"], "unknown")
        self.assertIn("rollback", err.exception.details["rollback_error"])
        self.assertEqual(self.locations["qwen3_asr"], "vram")
        with self.assertRaises(GatewayError):
            self.m.require_ready("hy_mt3")

    def test_failed_demotion_retains_last_occupant_and_never_reactivates(self):
        self.m.require_ready("qwen3_asr")

        def fail():
            self.locations["qwen3_asr"] = "error"
            raise RuntimeError("native migration failed")

        self.m._ram_loaders["qwen3_asr"] = fail
        with self.assertRaises(GatewayError) as err:
            self.m.unload("qwen3_asr")
        seen = err.exception.details["observed"]
        self.assertFalse(seen["inference_ready"])
        self.assertTrue(seen["last_verified_state"]["in_vram"])
        self.assertIn("qwen3_asr", self.m.vram_models)
        self.assertEqual(self.calls, [])
        with self.assertRaises(GatewayError):
            self.m.require_ready("qwen3_asr")

    def test_async_resource_waits_behind_running_inference(self):
        manager = TaskManager()
        release = threading.Event()
        entered = threading.Event()

        def busy():
            entered.set()
            release.wait(5)

        try:
            with patch("app.core.task_manager.task_manager", manager):
                manager.enqueue_resource(busy)
                self.assertTrue(entered.wait(2))
                self.m._busy = True
                accepted = self.m.start_async_op("preload_ram", "hy_mt3")
                self.assertTrue(accepted["accepted"])
                self.assertEqual(self.calls, [])
                self.m._busy = False
                release.set()
                wait_for(lambda: self.m.get_resource_op()["status"] == "succeeded")
                self.assertEqual(self.calls, [("hy_mt3", "ram")])
        finally:
            release.set()
            manager.shutdown()

    def test_small_gpu_admission_uses_working_set(self):
        m = VRAMManager()
        gib = 1024**3
        for mid, extra, cases in (
            ("minimax_h3", {"managed_activation_bytes": 2 * gib}, ((22.5, True), (40.0, True), (48, False))),
            ("flux3_klein", {"components": {"dit": {"cpu": 12 * gib}, "encoder": {"cpu": 8 * gib}}}, ((22.5, True), (36, False))),
        ):
            state = dict(device_bytes={"cpu": 30 * gib}, **extra)
            for total, allowed in cases:
                with patch.object(
                    m,
                    "get_gpu_stats",
                    return_value=dict(cuda_available=True, vram_free_gb=14, vram_total_gb=total),
                ):
                    if allowed:
                        m._capacity(mid, "vram", state)
                    else:
                        with self.assertRaisesRegex(GatewayError, "余量"):
                            m._capacity(mid, "vram", state)


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp)
        self.enterContext(patch.object(settings, "tmp_dir", self.root / "tmp"))
        self.enterContext(patch.object(settings, "output_dir", self.root / "out"))
        self.enterContext(
            patch.object(vram_manager, "require_ready", side_effect=lambda mid, details=None: [mid])
        )
        self.enterContext(patch("app.core.task_manager._capture_resource_snapshot", return_value={}))
        self.m = TaskManager()
        self.addCleanup(self.m.shutdown)
        self.m.open_ledger(self.root / "ledger")

    def test_cancelled_waiter_never_runs_and_drops_upload(self):
        acquired = threading.Event()
        release = threading.Event()

        def first(tid):
            acquired.set()
            release.wait(3)
            return {}

        self.m.submit("hy_mt3", first)
        self.assertTrue(acquired.wait(2))
        path = self.root / "upload"
        path.write_bytes(b"input")
        token = request_resources.set({"uploads": [str(path)]})
        calls = []
        try:
            second = self.m.submit("hy_mt3", lambda tid: calls.append(tid))
        finally:
            request_resources.reset(token)
        self.assertEqual(self.m.cancel(second["task_id"])["status"], "cancelled")
        self.assertFalse(path.exists())
        release.set()
        wait_for(lambda: not self.m.queue_metrics()["running"])
        self.assertEqual(calls, [])

    def test_cancel_wins_over_staged_success_and_hook_once(self):
        staged, release = threading.Event(), threading.Event()
        signals = []

        def work(tid):
            self.m.set_cancel_hook(tid, lambda: signals.append(tid))
            name = "image_" + tid + ".png"
            (self.m.output_dir(tid) / name).write_bytes(b"image")
            staged.set()
            release.wait(3)
            return dict(filename=name)

        tid = self.m.submit("hy_mt3", work)["task_id"]
        self.assertTrue(staged.wait(2))
        self.assertEqual(self.m.cancel(tid)["phase"], "cancelling")
        self.m.cancel(tid)
        release.set()
        wait_for(lambda: self.m.get(tid)["status"] == "cancelled")
        self.assertEqual(signals, [tid])
        self.assertFalse((settings.tmp_dir / "tasks" / tid).exists())
        self.assertFalse(settings.output_dir.exists())

    def test_shared_fifo_idempotency_and_restart(self):
        release = threading.Event()
        order = []

        def delayed(tid):
            release.wait(3)
            order.append("async")
            return {"text": "ok"}

        tok = request_resources.set({"key": "request-1", "uploads": []})
        try:
            rec = self.m.submit("hy_mt3", delayed, endpoint="a", request_details={"text": "one"})
            same = self.m.submit("hy_mt3", delayed, endpoint="a", request_details={"text": "one"})
            self.assertEqual(rec["task_id"], same["task_id"])
            with self.assertRaises(GatewayError):
                self.m.submit("hy_mt3", delayed, endpoint="a", request_details={"text": "two"})
        finally:
            request_resources.reset(tok)
        res = []

        def sync():
            def fn(tid):
                order.append("sync")
                return {"text": "two"}

            res.append(self.m.record_sync("hy_mt3", fn))

        thread = threading.Thread(target=sync)
        thread.start()
        wait_for(lambda: self.m.queue_metrics()["total"] == 2)
        release.set()
        thread.join(3)
        self.assertEqual(order, ["async", "sync"])
        self.assertEqual(res, [{"text": "two"}])
        self.m._ensure_repo().create_task(
            task_id="lost",
            node_boot_id=self.m.boot_id,
            model_id="hy_mt3",
            mode="async",
            endpoint="POST /api/v1/hy-mt3/translations",
            created_at=time.time(),
            params_summary={},
            request_details={},
            idempotency_key=None,
            request_fingerprint=None,
        )
        other = TaskManager()
        try:
            other.open_ledger(self.root / "ledger", previous_boot_id=self.m.boot_id)
            self.assertEqual(other.get("lost")["error"]["code"], "gateway_restarted")
            self.assertEqual(other.get(rec["task_id"])["status"], "succeeded")
        finally:
            other.shutdown()

    def test_cleanup_error_preserves_terminal_state_and_hidden_outputs(self):
        def work(tid):
            name = f"clip_{tid}.wav"
            (self.m.output_dir(tid) / name).write_bytes(b"ok")
            return dict(filename=name, url="")

        with (
            patch("app.core.task_manager.shutil.rmtree", side_effect=PermissionError("file busy")),
            self.assertLogs("gateway.tasks", level="WARNING"),
        ):
            tid = self.m.submit("hy_mt3", work)["task_id"]
            wait_for(lambda: self.m.get(tid)["status"] == "succeeded")
        self.assertTrue(self.m.is_cleanup_pending(tid))
        self.assertTrue((settings.output_dir / f"clip_{tid}.wav").is_file())
        with self.assertRaises(GatewayError) as exc:
            self.m.delete(tid)
        self.assertEqual(exc.exception.code, "cleanup_pending")
        other = TaskManager()
        try:
            other.open_ledger(self.root / "ledger", previous_boot_id=self.m.boot_id)
            self.assertFalse(other.is_cleanup_pending(tid))
            self.assertFalse((settings.tmp_dir / "tasks" / tid).exists())
        finally:
            other.shutdown()

    def test_cursor_with_equal_timestamps(self):
        repo = self.m._ensure_repo()
        for tid in ("b", "d", "a", "c"):
            repo.create_task(
                task_id=tid,
                node_boot_id=self.m.boot_id,
                model_id="hy_mt3",
                mode="async",
                endpoint="POST /api/v1/hy-mt3/translations",
                created_at=123.0,
                params_summary={},
                request_details={},
                idempotency_key=None,
                request_fingerprint=None,
            )
        first = self.m.list_tasks(active=True, limit=2)
        second = self.m.list_tasks(
            active=True, limit=2, cursor=(first[-1]["created_at"], first[-1]["task_id"])
        )
        self.assertEqual([r["task_id"] for r in first + second], ["d", "c", "b", "a"])

    def test_zero_binary_in_db_and_ephemeral_media_lifecycle(self):
        fake_b64 = "data:image/png;base64," + ("A" * 2048)

        def generate_img(tid):
            fname = f"flux_{tid}.png"
            (self.m.output_dir(tid) / fname).write_bytes(b"\x89PNG-ephemeral")
            return {
                "model": "flux3_klein",
                "images": [
                    {
                        "index": 0,
                        "filename": fname,
                        "url": f"/api/v1/files/{fname}",
                        "width": 1024,
                        "height": 1024,
                        "seed": 42,
                        "format": "png",
                    }
                ],
                "inline_preview": fake_b64,
            }

        submitted = self.m.submit(
            "flux3_klein",
            generate_img,
            params_summary={"prompt": "cat"},
            endpoint="POST /api/v1/flux3-klein/generations",
            request_details={"prompt": "cat", "reference_images": [fake_b64]},
        )
        tid = submitted["task_id"]
        wait_for(lambda: self.m.get(tid)["status"] == "succeeded")

        # 验证数据库列绝未存入原始 Base64 或二进制媒体字节
        raw_row = self.m._ensure_repo().get_task(tid, include_events=True)
        self.assertNotIn("AAAA", json.dumps(raw_row.request_details))
        self.assertNotIn("AAAA", json.dumps(raw_row.result_payload))
        self.assertTrue(raw_row.has_ephemeral_media)

        # 当前同一 boot_id 且本地文件存在时：media_available=True，签发有效下载链接
        same_node_view = self.m.get(tid, base_url="https://fixture.test")
        self.assertTrue(same_node_view["has_ephemeral_media"])
        self.assertTrue(same_node_view["media_available"])
        self.assertIn("/api/v1/files/", same_node_view["result"]["images"][0]["url"])

        # 换卡重启（新 boot_id）后：结构化任务记录完整保留，media_available 自动降级为 False 且剥离失效 URL
        restarted = TaskManager()
        try:
            restarted.open_ledger(self.root / "ledger", boot_id="new_colab_instance_boot")
            after_reboot = restarted.get(tid, base_url="https://fixture.test")
            self.assertEqual(after_reboot["status"], "succeeded")
            self.assertTrue(after_reboot["has_ephemeral_media"])
            self.assertFalse(after_reboot["media_available"])
            self.assertIsNone(after_reboot["result"]["images"][0]["url"])
            self.assertEqual(after_reboot["result"]["images"][0]["width"], 1024)
        finally:
            restarted.shutdown()

    def test_utf8_jsonb_byte_budget_prevents_pg_check_violation(self):
        # 30,000 个汉字 = 90,000 UTF-8 字节 (> 65,536)，8,000 个时间戳 (> 262,144)
        huge_cn_text = "多模态网关持久化测试" * 3000
        huge_timestamps = [
            {"text": "测试词条", "start_time": round(i * 0.2, 2), "end_time": round(i * 0.2 + 0.18, 2)}
            for i in range(8000)
        ]
        out = self.m.record_sync(
            "qwen3_asr",
            lambda _tid: {
                "model": "qwen3_asr",
                "text": "完整转写结果正文保留",
                "timestamps": huge_timestamps,
                "elapsed_sec": 3.2,
            },
            params_summary={"language": "Chinese"},
            endpoint="POST /api/v1/qwen3-asr/transcriptions",
            request_details={"context": huge_cn_text, "texts": [huge_cn_text[:2000]] * 40},
        )
        # 同步调用返回值本身保持原始结果完整返回给调用方
        self.assertEqual(len(out["timestamps"]), 8000)

        # 数据库归档行严格受控于 PostgreSQL pg_column_size 上限之内
        items = self.m.list_tasks(model="qwen3_asr", limit=1)
        raw_row = self.m._ensure_repo().get_task(items[0]["task_id"], include_events=False)
        req_bytes = len(json.dumps(raw_row.request_details, ensure_ascii=False).encode("utf-8"))
        res_bytes = len(json.dumps(raw_row.result_payload, ensure_ascii=False).encode("utf-8"))
        self.assertLess(req_bytes, 60000)
        self.assertLess(res_bytes, 240000)
        self.assertEqual(raw_row.result_payload["text"], "完整转写结果正文保留")


class RestTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, base_url="https://fixture.test")
        self.addCleanup(self.client.close)
        self.enterContext(patch.object(settings, "api_key", secrets.token_urlsafe(32)))
        self.headers = {"X-API-Key": settings.api_key}

    def test_header_auth_scoped_range_rotation_and_minimal_ping(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(settings, "output_dir", Path(tmp)))
        (Path(tmp) / "movie.mp4").write_bytes(b"0123456789")
        signed = scoped_url("", "files", "movie.mp4")
        self.assertNotIn(settings.api_key, signed)
        self.assertEqual(self.client.head(signed).status_code, 200)
        self.assertEqual(self.client.get(signed, headers={"Range": "bytes=2-4"}).content, b"234")
        self.assertEqual(self.client.get(signed.replace("movie.mp4", "other.mp4")).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/v1/system/disk/sync" + signed[signed.index("?") :], json={"model": "hy_mt3"}
            ).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/v1/system/models").status_code, 401)
        self.assertEqual(
            set(self.client.get("/api/v1/system/ready", headers=self.headers).json()),
            {"status", "commit", "boot_id", "version"},
        )
        self.assertEqual(self.client.get("/api/v1/system/ready").status_code, 401)
        self.assertEqual(set(self.client.get("/api/v1/system/health/ping").json()), {"boot_id", "status"})
        response = self.client.get("/api/v1/tasks?active=true", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("set-cookie", response.headers)
        self.assertEqual(self.client.get("/api/v1/tasks?active=true").status_code, 401)
        with patch.object(settings, "api_key", secrets.token_urlsafe(32)):
            self.assertEqual(self.client.get(signed).status_code, 401)
            self.assertEqual(self.client.get("/api/v1/tasks").status_code, 401)
        with patch("app.auth.time.time", return_value=time.time() + 7205):
            self.assertEqual(self.client.get(signed).status_code, 401)

    def test_active_list_returns_all_and_explicit_pagination_still_works(self):
        from app.routers import system

        manager = TaskManager()
        self.addCleanup(manager.shutdown)
        repo = manager._ensure_repo()
        base_ts = 1_700_000_000.0
        for n in range(231):
            tid = str(n)
            repo.create_task(
                task_id=tid,
                node_boot_id=manager.boot_id,
                model_id="hy_mt3",
                mode="sync" if n == 0 else "async",
                endpoint="POST /api/v1/hy-mt3/translations",
                created_at=base_ts + n,
                params_summary={"idx": n},
                request_details={"idx": n},
                idempotency_key=None,
                request_fingerprint=None,
            )
        repo.mark_succeeded(
            task_id="0",
            finished_at=base_ts + 1,
            created_at=base_ts,
            started_at=base_ts,
            result={"translated_text": "done"},
            media_files=[],
            after_snapshot={},
            seq=2,
        )
        with patch.object(system, "task_manager", manager):

            def page(query):
                return self.client.get("/api/v1/tasks" + query, headers=self.headers).json()

            # 超过 200 条绝不淘汰，默认页码 page=1, page_size=20，总数为 231
            default_res = page("")
            self.assertEqual(default_res["count"], 20)
            self.assertEqual(default_res["page"], 1)
            self.assertEqual(default_res["page_size"], 20)
            self.assertEqual(default_res["total"], 231)
            self.assertEqual(
                (page("?active=true")["count"], page("?active=true")["next_cursor"]), (230, None)
            )
            # 标准页码分页与 mode 筛选（同时包含 items 与 tasks）
            paged = page("?page=12&page_size=20")
            self.assertEqual((paged["total"], paged["page"], paged["count"]), (231, 12, 11))
            self.assertEqual(len(paged["items"]), 11)
            self.assertEqual(paged["items"], paged["tasks"])
            sync_only = page("?mode=sync&page=1&page_size=20")
            self.assertEqual((sync_only["total"], sync_only["items"][0]["task_id"]), (1, "0"))
            # 游标分页向后兼容
            first = page("?active=true&limit=100")
            self.assertEqual(first["count"], 100)
            second = page("?active=true&limit=100&cursor=" + first["next_cursor"])
            self.assertTrue(
                set(x["task_id"] for x in first["tasks"]).isdisjoint(x["task_id"] for x in second["tasks"])
            )

    def test_all_business_routes_reject_before_receipt(self):
        paths = {m: spec.endpoint for m, spec in settings.model_specs.items()}
        with patch.object(
            vram_manager,
            "_ensure_local_disk_ready",
            side_effect=GatewayError("local_disk_not_ready", "SSD", 409),
        ):
            for mid, path in paths.items():
                payload = (
                    {"text": "hello", "target_lang": "Chinese", "sync": False} if mid == "hy_mt3" else {}
                )
                res = self.client.post(path, headers=self.headers, json=payload)
                self.assertEqual(res.status_code, 409, (mid, res.text))
                self.assertEqual(res.json()["error"]["code"], "local_disk_not_ready")

    def test_absolute_urls_only_use_configured_or_trusted_origin(self):
        from app.auth import build_base_url
        from starlette.requests import Request

        req = Request(
            dict(
                type="http",
                method="GET",
                scheme="http",
                server=("127.0.0.1", 8000),
                client=("127.0.0.1", 1000),
                path="/",
                query_string=b"",
                headers=[
                    (b"host", b"127.0.0.1:8000"),
                    (b"x-forwarded-host", b"trusted.test"),
                    (b"x-forwarded-proto", b"https"),
                ],
            )
        )
        with patch.dict(
            os.environ,
            {
                "AI_STUDIO_PUBLIC_ORIGIN": "",
                "AI_STUDIO_PUBLIC_ORIGIN_FILE": "",
                "AI_STUDIO_TRUSTED_PROXY_HOSTS": "",
            },
        ):
            self.assertEqual(build_base_url(req), "http://127.0.0.1:8000")
            with patch.dict(os.environ, {"AI_STUDIO_TRUSTED_PROXY_HOSTS": "trusted.test"}):
                self.assertEqual(build_base_url(req), "https://trusted.test")
            with patch.dict(os.environ, {"AI_STUDIO_PUBLIC_ORIGIN": "https://published.test"}):
                self.assertEqual(build_base_url(req), "https://published.test")
            cf_req = Request(
                dict(
                    type="http",
                    method="GET",
                    scheme="http",
                    server=("127.0.0.1", 8000),
                    client=("127.0.0.1", 1000),
                    path="/",
                    query_string=b"",
                    headers=[
                        (b"host", b"127.0.0.1:8000"),
                        (b"x-forwarded-host", b"demo-gateway-node.trycloudflare.com"),
                        (b"x-forwarded-proto", b"https"),
                    ],
                )
            )
            self.assertEqual(build_base_url(cf_req), "https://demo-gateway-node.trycloudflare.com")

    def test_http_submission_publication_and_scoped_expiry(self):
        from urllib.parse import urlsplit, parse_qs
        from app.services.hy_mt3 import hy_mt3_service

        with TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            folder = Path(tmp)
            for key, choice in (("tmp_dir", folder / "tmp"), ("output_dir", folder / "out")):
                stack.enter_context(patch.object(settings, key, choice))
            stack.enter_context(patch.dict(os.environ, {"AI_STUDIO_LOCAL_CACHE_DIR": str(folder / "ssd")}))
            stack.enter_context(patch.object(vram_manager, "require_ready", return_value=["hy_mt3"]))
            stack.enter_context(patch("app.core.task_manager._capture_resource_snapshot", return_value={}))
            from app.core.task_manager import task_manager

            def translate(req, task_id):
                name = f"fixture_{task_id}.wav"
                (task_manager.output_dir(task_id) / name).write_bytes(b"media")
                return dict(translated_text="fixture", filename=name, url="")

            stack.enter_context(patch.object(hy_mt3_service, "translate", side_effect=translate))
            with TestClient(app, base_url="https://fixture.test") as client:
                ready = client.get("/api/v1/system/health", headers=self.headers)
                self.assertEqual(ready.status_code, 200, ready.text)
                models = client.get("/api/v1/system/models", headers=self.headers).json()["models"]
                self.assertEqual(len(models), 6)
                payload = dict(text="text", target_lang="English", sync=False)
                endpoint = settings.model_specs["hy_mt3"].endpoint
                rec = client.post(endpoint, headers=self.headers, json=payload)
                self.assertEqual(rec.status_code, 202, rec.text)
                tid = rec.json()["task_id"]
                wait_for(lambda: task_manager.get(tid)["status"] == "succeeded")
                expiry = int(time.time()) + 45
                poll = scoped_url("", "tasks", tid, expiry)
                task = client.get(poll).json()
                for url in (task["poll_url"], task["result"]["url"]):
                    self.assertEqual(parse_qs(urlsplit(url).query)["exp"], [str(expiry)])
                self.assertEqual(
                    client.get(task["result"]["url"], headers={"Range": "bytes=1-2"}).content, b"ed"
                )
                payload["sync"] = True
                sync_res = client.post(endpoint, headers=self.headers, json=payload).json()
                self.assertEqual(sync_res["translated_text"], "fixture")
                self.assertTrue(sync_res["url"].startswith("https://fixture.test/api/v1/files/"))


class ReviewerRegressionTests(unittest.TestCase):
    """针对独立验收发现的后端与部署缺陷逐项回归校验。"""

    def setUp(self):
        self.tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(self.tmp)
        self.enterContext(patch.object(settings, "tmp_dir", self.root / "tmp"))
        self.enterContext(patch.object(settings, "output_dir", self.root / "out"))
        self.enterContext(patch.object(settings, "api_key", secrets.token_urlsafe(32)))
        self.enterContext(patch("app.core.task_manager._capture_resource_snapshot", return_value={}))
        settings.ensure_runtime_dirs()
        self.headers = {"X-API-Key": settings.api_key}

    def test_01_minimax_h3_supports_true_sync_and_async_modes(self):
        from app.services.minimax_h3 import minimax_h3_service

        def fake_generate(req, task_id=None, **kwargs):
            name = f"minimax_h3_{task_id}.mp4"
            out = task_manager.output_dir(task_id) / name
            out.write_bytes(b"\x00\x00\x00\x18ftypmp42")
            return {
                "model": "minimax_h3",
                "filename": name,
                "url": f"/api/v1/files/{name}",
                "width": 896,
                "height": 512,
                "fps": 24,
                "frame_length": 49,
                "seed": 7,
                "elapsed_sec": 1.25,
            }

        from app.core.task_manager import task_manager

        with (
            patch.object(vram_manager, "require_ready", return_value=["minimax_h3"]),
            patch.object(minimax_h3_service, "generate", side_effect=fake_generate),
            TestClient(app, base_url="https://fixture.test") as client,
        ):
            # 1) sync=True 必须同步返回 200 与视频结果，且入库 mode="sync"
            sync_resp = client.post(
                "/api/v1/minimax-h3/generations",
                headers=self.headers,
                json={"prompt": "sunrise ocean", "sync": True},
            )
            self.assertEqual(sync_resp.status_code, 200, sync_resp.text)
            body = sync_resp.json()
            self.assertEqual(body["model"], "minimax_h3")
            self.assertIn("/api/v1/files/minimax_h3_", body["url"])

            sync_tasks = client.get("/api/v1/tasks?model=minimax_h3&mode=sync", headers=self.headers).json()
            self.assertEqual(sync_tasks["total"], 1)
            self.assertEqual(sync_tasks["items"][0]["status"], "succeeded")

            # 2) 默认 sync=False 保持 202 异步提交
            async_resp = client.post(
                "/api/v1/minimax-h3/generations",
                headers=self.headers,
                json={"prompt": "sunrise ocean"},
            )
            self.assertEqual(async_resp.status_code, 202, async_resp.text)
            tid = async_resp.json()["task_id"]
            wait_for(lambda: task_manager.get(tid)["status"] == "succeeded")

    def test_02_11kb_audio_base64_and_media_fields_never_leak_to_db(self):
        import base64

        raw_pcm = bytes((i * 31) % 256 for i in range(8400))  # 编码后约 11.2 KB Base64
        b64_str = base64.b64encode(raw_pcm).decode("ascii")
        self.assertGreater(len(b64_str), 11000)
        marker = b64_str[40:120]

        indented_b64 = "\n  ".join(b64_str[i : i + 76] for i in range(0, len(b64_str), 76))
        spaced_b64 = " ".join(b64_str[i : i + 64] for i in range(0, len(b64_str), 64))
        short_b64 = base64.b64encode(b"RIFF____WAVEfmt_short_clip_data_payload").decode("ascii")

        tm = TaskManager()
        self.addCleanup(tm.shutdown)
        tm.open_ledger(self.root / "sanitized.sqlite3", boot_id="boot_sanitize")

        with patch.object(vram_manager, "require_ready", return_value=["qwen3_asr"]):
            tm.record_sync(
                "qwen3_asr",
                lambda _tid: {"text": "你好世界", "elapsed_sec": 0.4},
                params_summary={"audio": f"data:audio/wav;rate=16000;channels=1;base64,{b64_str}"},
                endpoint="POST /api/v1/qwen3-asr/transcriptions",
                request_details={
                    "audio_data_uri": f"data:audio/wav;rate=16000;channels=1;base64,{b64_str}",
                    "audio_wrapped": indented_b64,
                    "clip_as_text": spaced_b64,
                    "short_wraps": "\n".join(b64_str[i : i + 16] for i in range(0, len(b64_str), 16)),
                    "audio_base64": short_b64,
                    "reference_url": "https://cdn.example.com/clean_sample.wav",
                },
            )
        tid = tm.list_tasks(limit=1)[0]["task_id"]
        row = tm._ensure_repo().get_task(tid, include_events=False)
        dumped = json.dumps(
            {"summary": row.params_summary, "details": row.request_details, "result": row.result_payload},
            ensure_ascii=False,
        )
        self.assertNotIn(marker, dumped)
        self.assertNotIn(short_b64, dumped)
        self.assertNotIn(b64_str[64:128], dumped)
        self.assertTrue(row.request_details["short_wraps"].startswith("<base64 "))
        self.assertIn("<data-uri ", dumped)
        self.assertIn("<base64 ", dumped)
        self.assertEqual(row.request_details["reference_url"], "https://cdn.example.com/clean_sample.wav")

    def test_html_media_and_normal_english_survive_archiving_correctly(self):
        import base64

        media = base64.b64encode(bytes(range(256)) * 32).decode()
        transcript = ("international cooperation improves telecommunications interoperability and standardization "
                      "while preserving environmental accountability transparency and organizational responsibilities")
        spaced = " \n\t ".join(media[i : i + 64] for i in range(0, len(media), 64))
        html = (f'<article><p>{transcript}</p><audio src="data:audio/wav;base64,{media}"></audio>'
                f'<audio src="data:audio/wav;base64,{spaced}"></audio><p>End of recording.</p></article>')
        manager = TaskManager()
        self.addCleanup(manager.shutdown)
        with patch.object(vram_manager, "require_ready", return_value=["hy_mt3"]):
            result = manager.record_sync("hy_mt3", lambda _: {"translated_text": html, "text": transcript},
                                         request_details={"text": html})
        self.assertEqual(result["translated_text"], html)
        row = manager.list_tasks(limit=1)[0]
        for archived in (row["request_details"]["text"], row["result"]["translated_text"]):
            self.assertIn(transcript, archived)
            self.assertIn("</audio><p>End of recording.</p></article>", archived)
            self.assertNotIn(media[:60], archived)
            self.assertNotIn(media[64:128], archived)
        self.assertEqual(row["result"]["text"], transcript)

        # 验证超长路径合法直链、多行英文术语表与多行英文标识符列表绝不被误伤
        long_url = (
            "https://cdn.example.com/storage/v1/object/public/ai-studio-media-archive/"
            + "segment_" * 18
            + "sample_clip.wav"
        )
        glossary_lines = "\n".join(
            [
                "VRAM=Video_Memory",
                "SSD=Solid_State_Drive",
                "ASR=Automatic_Speech_Recognition",
                "LLM=Large_Language_Model",
                "RLS=Row_Level_Security",
                "API=Application_Programming_Interface",
            ]
        )
        identifier_lines = "\n".join(
            [
                "authentication_service",
                "database_connection_pool",
                "inference_task_scheduler",
                "model_resource_capsule",
                "translation_stage_view",
                "ephemeral_media_notice",
            ]
        )
        html_with_long_link = f'<p><a href="{long_url}">Download</a></p>'
        with patch.object(vram_manager, "require_ready", return_value=["hy_mt3"]):
            manager.record_sync(
                "hy_mt3",
                lambda _: {
                    "translated_text": glossary_lines,
                    "identifiers": identifier_lines,
                    "html_link": html_with_long_link,
                },
                request_details={
                    "reference_url": long_url,
                    "glossary_raw": glossary_lines,
                    "identifiers": identifier_lines,
                },
            )
        latest = manager.list_tasks(limit=1)[0]
        self.assertEqual(latest["request_details"]["reference_url"], long_url)
        self.assertEqual(latest["request_details"]["glossary_raw"], glossary_lines)
        self.assertEqual(latest["request_details"]["identifiers"], identifier_lines)
        self.assertEqual(latest["result"]["translated_text"], glossary_lines)
        self.assertEqual(latest["result"]["identifiers"], identifier_lines)
        self.assertEqual(latest["result"]["html_link"], html_with_long_link)

    def test_normalized_sqlite_import_keeps_task_node_media_and_events_once(self):
        from app.db.models import GatewayNode

        source = settings.tmp_dir / "tasks.sqlite3"
        local = TaskManager()
        self.addCleanup(local.shutdown)
        local.open_ledger(source, boot_id="old-instance")
        repo = local._ensure_repo()
        repo.create_task(task_id="old-image", node_boot_id="old-instance", model_id="flux3_klein",
                         mode="sync", endpoint="/images", created_at=10, params_summary={}, request_details={},
                         idempotency_key="old-key", request_fingerprint="test")
        repo.mark_succeeded(task_id="old-image", finished_at=12, created_at=10, started_at=11,
                            result={"images": [{"filename": "old-image.png", "url": "/api/v1/files/old-image.png"}]},
                            media_files=["old-image.png"], after_snapshot={}, seq=3)
        local.shutdown()
        target = TaskManager()
        self.addCleanup(target.shutdown)
        target.open_ledger(self.root / "destination.sqlite3", boot_id="new-instance")
        archived = target.get("old-image")
        self.assertEqual(archived["node_boot_id"], "old-instance")
        self.assertFalse(archived["media_available"])
        self.assertEqual(archived["media_files"], ["old-image.png"])
        self.assertFalse(archived["result"]["images"][0].get("url"))
        dest = target._ensure_repo()
        self.assertEqual(dest.migrate_legacy_sqlite(source), 0)
        self.assertEqual([e.seq for e in dest.find_by_idempotency_key("old-key").events], [1, 3])
        with dest._session_factory() as session:
            self.assertEqual(session.get(GatewayNode, "old-instance").status, "offline")

    def test_03_legacy_sqlite_tasks_migrated_automatically_with_sanitization(self):
        import base64
        import sqlite3

        legacy_file = settings.tmp_dir / "tasks.sqlite3"
        raw_b64 = base64.b64encode(b"\x01\x02\x03" * 4000).decode("ascii")
        legacy_doc = {
            "task_id": "legacy_task_0001",
            "model": "qwen3_asr",
            "mode": "sync",
            "endpoint": "POST /api/v1/qwen3-asr/transcriptions",
            "status": "succeeded",
            "seq": 2,
            "created_at": 1710000100.0,
            "started_at": 1710000100.1,
            "finished_at": 1710000101.6,
            "elapsed_sec": 1.5,
            "params_summary": {"language": "Chinese"},
            "request_details": {"audio": f"data:audio/wav;rate=16000;base64,{raw_b64}"},
            "result": {"text": "历史迁移记录保留"},
            "timeline": [
                {"ts": 1710000100.0, "elapsed_sec": 0.0, "stage": "同步调用", "status": "info", "message": "旧版记录"},
                {"ts": 1710000101.6, "elapsed_sec": 1.5, "stage": "完成", "status": "ok", "message": "成功"},
            ],
            "vram_snapshot": {},
        }
        with contextlib.closing(sqlite3.connect(legacy_file)) as conn:
            conn.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, data TEXT NOT NULL)")
            conn.execute("INSERT INTO tasks (id, data) VALUES (?, ?)", ("legacy_task_0001", json.dumps(legacy_doc)))
            conn.commit()

        tm = TaskManager()
        self.addCleanup(tm.shutdown)
        # 模拟升级到独立新数据库，同时自动扫描 settings.tmp_dir / "tasks.sqlite3" 完成迁移
        tm.open_ledger(self.root / "pg_simulated_target.sqlite3", boot_id="boot_upgraded")

        migrated = tm.get("legacy_task_0001")
        self.assertIsNotNone(migrated)
        self.assertEqual(migrated["result"]["text"], "历史迁移记录保留")
        self.assertEqual(len(migrated["timeline"]), 2)
        self.assertNotIn(raw_b64[:60], json.dumps(migrated["request_details"]))

        with contextlib.closing(sqlite3.connect(legacy_file)) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("tasks_migrated_v5", tables)

    def test_04_alembic_rls_migration_covers_all_public_tables(self):
        rls_mig = (Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0002_enable_rls_policies.py").read_text(
            encoding="utf-8"
        )
        for tbl in ("gateway_nodes", "inference_tasks", "task_timeline_events", "alembic_version"):
            self.assertIn(tbl, rls_mig)
        lowered = rls_mig.lower()
        self.assertIn("enable row level security", lowered)
        self.assertIn("revoke all on table", lowered)
        self.assertIn("create policy", lowered)

    def test_05_idempotency_key_rejects_different_audio_base64_and_different_uploads(self):
        import base64
        from app.services.qwen3_asr_client import qwen3_asr_client

        audio_a = base64.b64encode(b"A" * 8400).decode("ascii")
        audio_b = base64.b64encode(b"B" * 8400).decode("ascii")
        # 长度完全一致，脱敏后占位符也完全一致，但原始字节不同，绝不能串任务
        self.assertEqual(len(audio_a), len(audio_b))

        with (
            patch.object(vram_manager, "require_ready", return_value=["qwen3_asr"]),
            patch.object(
                qwen3_asr_client,
                "transcribe",
                side_effect=lambda req, uploaded=None, **kw: {
                    "model": "qwen3_asr",
                    "text": "ok",
                    "language": "Chinese",
                    "elapsed_sec": 0.2,
                },
            ),
            TestClient(app, base_url="https://fixture.test") as client,
        ):
            headers = {**self.headers, "Idempotency-Key": "same-idem-audio-json"}
            lookup = "/api/v1/tasks/by-key"
            self.assertIsNone(client.get(lookup, headers=headers).json())
            r1 = client.post(
                "/api/v1/qwen3-asr/transcriptions",
                headers=headers,
                json={"audio": f"data:audio/wav;base64,{audio_a}", "sync": True},
            )
            self.assertEqual(r1.status_code, 200, r1.text)

            saved = client.get(lookup, headers=headers)
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()["status"], "succeeded")
            self.assertEqual(saved.json()["model"], "qwen3_asr")

            # 换不同音频但复用同一幂等键 -> 必须 409 idempotency_conflict
            r2 = client.post(
                "/api/v1/qwen3-asr/transcriptions",
                headers=headers,
                json={"audio": f"data:audio/wav;base64,{audio_b}", "sync": True},
            )
            self.assertEqual(r2.status_code, 409, r2.text)
            self.assertEqual(r2.json()["error"]["code"], "idempotency_conflict")

            # Multipart 文件上传场景：两份不同音频文件复用同一幂等键 -> 同样必须 409
            mp_headers = {**self.headers, "Idempotency-Key": "same-idem-audio-upload"}
            u1 = client.post(
                "/api/v1/qwen3-asr/transcriptions",
                headers=mp_headers,
                data={"sync": "true"},
                files={"file": ("clip.wav", b"WAVE_CONTENT_ONE_1111", "audio/wav")},
            )
            self.assertEqual(u1.status_code, 200, u1.text)

            u2 = client.post(
                "/api/v1/qwen3-asr/transcriptions",
                headers=mp_headers,
                data={"sync": "true"},
                files={"file": ("clip.wav", b"WAVE_CONTENT_TWO_2222", "audio/wav")},
            )
            self.assertEqual(u2.status_code, 409, u2.text)
            self.assertEqual(u2.json()["error"]["code"], "idempotency_conflict")

    def test_two_gateways_claim_one_idempotent_task_before_execution(self):
        from concurrent.futures import ThreadPoolExecutor

        managers = [TaskManager(), TaskManager()]
        barrier = threading.Barrier(2)
        executed = []

        def worker(manager):
            token = request_resources.set({"key": "same-client-retry", "uploads": []})
            try:
                return manager.submit("hy_mt3", lambda tid: executed.append(tid) or {"text": "ok"},
                                      endpoint="/translations", request_details={"text": "hello"})["task_id"]
            finally:
                request_resources.reset(token)

        for manager in managers:
            self.addCleanup(manager.shutdown)
            manager.open_ledger(self.root / "shared.sqlite3")
            repo = manager._ensure_repo()
            def meet_before_insert(*args, original=repo.create_task, **kwargs):
                barrier.wait(timeout=5)
                return original(*args, **kwargs)
            self.enterContext(patch.object(repo, "create_task", side_effect=meet_before_insert))
        with patch.object(vram_manager, "require_ready", return_value=["hy_mt3"]), ThreadPoolExecutor(2) as pool:
            ids = list(pool.map(worker, managers))
            wait_for(lambda: managers[0].get(ids[0])["status"] == "succeeded")
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(executed, [ids[0]])
        self.assertEqual(managers[0].queue_metrics()["total"], 1)

    def test_06_gateway_restart_does_not_fail_other_online_node_tasks(self):
        shared_db = self.root / "shared_cluster.sqlite3"
        node_a = TaskManager()
        self.addCleanup(node_a.shutdown)
        node_a.open_ledger(shared_db, boot_id="node_a_online")
        node_a.register_current_node(
            boot_id="node_a_online",
            gpu_name="NVIDIA A100",
            vram_total_gb=80.0,
            ram_total_gb=160.0,
            public_origin="https://node-a.trycloudflare.com",
            app_version="5.0.0",
            git_commit="aaaa111",
        )
        repo_a = node_a._ensure_repo()
        now = time.time()
        repo_a.create_task(
            task_id="task_on_online_node_a",
            node_boot_id="node_a_online",
            model_id="minimax_h3",
            mode="async",
            endpoint="POST /api/v1/minimax-h3/generations",
            created_at=now,
            params_summary={},
            request_details={},
            idempotency_key=None,
            request_fingerprint=None,
        )
        repo_a.mark_running(task_id="task_on_online_node_a", started_at=now, created_at=now, before_snapshot={}, seq=2)

        # 登记一个已下线节点 B 的孤儿运行中任务 + 节点 C 自身上次崩溃遗留任务
        repo_a.register_node(
            boot_id="node_b_offline",
            gpu_name="L4",
            vram_total_gb=22.5,
            ram_total_gb=52.0,
            public_origin=None,
            app_version="5.0.0",
            git_commit="bbbb222",
        )
        repo_a.mark_node_offline("node_b_offline")
        repo_a.ensure_node_exists("node_c_reboot")
        for tid, owner in (("task_on_offline_node_b", "node_b_offline"), ("task_on_restarting_node_c", "node_c_reboot")):
            repo_a.create_task(
                task_id=tid,
                node_boot_id=owner,
                model_id="hy_mt3",
                mode="async",
                endpoint="POST /api/v1/hy-mt3/translations",
                created_at=now,
                params_summary={},
                request_details={},
                idempotency_key=None,
                request_fingerprint=None,
            )

        from datetime import datetime, timezone
        from app.db.models import GatewayNode

        with repo_a._session_factory() as session:
            session.get(GatewayNode, "node_a_online").last_heartbeat_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
            session.commit()

        # 节点 C 启动并执行崩溃恢复：绝不能误杀在线节点 A 的任务
        node_c = TaskManager()
        self.addCleanup(node_c.shutdown)
        node_c.open_ledger(shared_db, boot_id="node_c_reboot")

        self.assertEqual(node_c.get("task_on_online_node_a")["status"], "running")
        self.assertEqual(node_c.get("task_on_offline_node_b")["status"], "failed")
        self.assertEqual(node_c.get("task_on_restarting_node_c")["status"], "failed")

    def test_07_old_session_strips_download_urls_across_all_endpoints_and_blocks_file_access(self):
        from app.routers import system

        ledger_db = self.root / "session_isolation.sqlite3"
        old_tm = TaskManager()
        self.addCleanup(old_tm.shutdown)
        old_tm.open_ledger(ledger_db, boot_id="old_session_boot")
        tid = "aa11bb22cc33dd44ee55ff6677889900"
        fname = f"flux3_klein_{tid}_0.png"
        settings.output_dir.mkdir(parents=True, exist_ok=True)
        (settings.output_dir / fname).write_bytes(b"\x89PNG\r\n\x1a\nFAKE")
        repo_old = old_tm._ensure_repo()
        now = time.time()
        repo_old.create_task(
            task_id=tid,
            node_boot_id="old_session_boot",
            model_id="flux3_klein",
            mode="async",
            endpoint="POST /api/v1/flux3-klein/generations",
            created_at=now,
            params_summary={},
            request_details={},
            idempotency_key=None,
            request_fingerprint=None,
        )
        repo_old.mark_succeeded(
            task_id=tid,
            finished_at=now + 1,
            created_at=now,
            started_at=now,
            result={"images": [{"index": 0, "filename": fname, "url": f"/api/v1/files/{fname}", "width": 1024, "height": 1024}]},
            media_files=[fname],
            after_snapshot={},
            seq=2,
        )
        old_tm.shutdown()

        # 新实例启动（即便本地同名文件碰巧还在，因 boot_id 已变，严禁暴露旧会话下载链接或文件流）
        with TestClient(app, base_url="https://fixture.test") as client:
            new_tm = TaskManager()
            self.addCleanup(new_tm.shutdown)
            new_tm.open_ledger(ledger_db, boot_id="brand_new_session_boot")
            with (
                patch.object(system, "task_manager", new_tm),
                patch("app.core.task_manager.task_manager", new_tm),
            ):
                # 1) base_url=None 内部调用同样剥离 URL
                raw_view = new_tm.get(tid, base_url=None)
                self.assertFalse(raw_view["media_available"])
                self.assertIsNone(raw_view["result"]["images"][0]["url"])

                # 2) 管理密钥 GET /api/v1/tasks/{tid}
                api_view = client.get(f"/api/v1/tasks/{tid}", headers=self.headers).json()
                self.assertFalse(api_view["media_available"])
                self.assertIsNone(api_view["result"]["images"][0]["url"])

                # 3) scoped poll_url GET /api/v1/tasks/{tid}?exp=...&sig=... 绝不能把 None 重新签回下载链接
                poll_path = scoped_url("", "tasks", tid, int(time.time()) + 120)
                scoped_view = client.get(poll_path).json()
                self.assertFalse(scoped_view["media_available"])
                self.assertIsNone(scoped_view["result"]["images"][0]["url"])

                # 4) 直接下载旧会话媒体文件返回 404
                file_path = scoped_url("", "files", fname, int(time.time()) + 120)
                self.assertEqual(client.get(file_path).status_code, 404)

    def test_15_ensure_frontend_detects_stale_dist_after_source_upgrade(self):
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import ensure_frontend

        fake_repo = self.root / "fake_repo"
        fe = fake_repo / "frontend"
        (fe / "src").mkdir(parents=True)
        (fe / "dist").mkdir(parents=True)
        (fe / "package.json").write_text('{"name":"fe"}', encoding="utf-8")
        (fe / "index.html").write_text("<html></html>", encoding="utf-8")
        (fe / "src" / "App.vue").write_text("<template>v1</template>", encoding="utf-8")
        # 模拟旧部署遗留了 dist/index.html 但无指纹或指纹已过期
        (fe / "dist" / "index.html").write_text("<html>old</html>", encoding="utf-8")

        fresh, h1 = ensure_frontend.is_frontend_up_to_date(fake_repo)
        self.assertFalse(fresh, "缺少 .build-stamp.json 的旧产物必须判定为过期需重编")

        (fe / "dist" / ".build-stamp.json").write_text(json.dumps({"source_hash": h1}), encoding="utf-8")
        self.assertTrue(ensure_frontend.is_frontend_up_to_date(fake_repo)[0])

        # 模拟 git pull 更新了任意前端源码文件
        (fe / "src" / "App.vue").write_text("<template>v2-upgraded</template>", encoding="utf-8")
        fresh_after_pull, h2 = ensure_frontend.is_frontend_up_to_date(fake_repo)
        self.assertNotEqual(h1, h2)
        self.assertFalse(fresh_after_pull, "源码更新后即使 dist/index.html 存在也必须触发重编")

    def test_16_public_origin_trailing_slash_and_late_node_sync(self):
        from sqlalchemy import select
        from app.auth import public_origin
        from app.core.task_manager import TaskManager
        from app.db.models import GatewayNode
        from app.routers import system

        origin_file = self.root / "processes.json"
        boot = "colab_late_origin_boot"
        # 1) 旧 boot 记录不能被误读
        origin_file.write_text(
            json.dumps({"boot": "stale_boot", "public_origin": "https://old.trycloudflare.com/"}),
            encoding="utf-8",
        )
        with patch.dict(
            os.environ,
            {
                "AI_STUDIO_PUBLIC_ORIGIN": "",
                "AI_STUDIO_PUBLIC_ORIGIN_FILE": str(origin_file),
                "AI_STUDIO_BOOT_ID": boot,
            },
        ):
            self.assertEqual(public_origin(), "")

            # 2) Colab 启动顺序：先写入无 public_origin 的节点记录，再由隧道写回带末尾斜杠的地址
            origin_file.write_text(json.dumps({"boot": boot}), encoding="utf-8")
            ledger_db = self.root / "late_origin.sqlite3"
            tm = TaskManager()
            self.addCleanup(tm.shutdown)
            tm.open_ledger(
                ledger_db,
                boot_id=boot,
                node_info=dict(gpu_name="L4", vram_total_gb=22.5, ram_total_gb=53.0, public_origin=None),
            )
            origin_file.write_text(
                json.dumps({"boot": boot, "public_origin": "https://fresh-node.trycloudflare.com/"}),
                encoding="utf-8",
            )
            self.assertEqual(public_origin(), "https://fresh-node.trycloudflare.com")

            with (
                TestClient(app, base_url="https://fixture.test") as client,
                patch.object(system, "task_manager", tm),
            ):
                resp = client.get("/api/v1/system/ready", headers=self.headers)
                self.assertEqual(resp.status_code, 200)

            with tm._ensure_repo()._session_factory() as session:
                node = session.scalar(select(GatewayNode).where(GatewayNode.boot_id == boot))
                self.assertIsNotNone(node)
                self.assertEqual(node.public_origin, "https://fresh-node.trycloudflare.com")

    def test_17_remote_media_url_blocks_ssrf_and_redirects(self):
        from unittest.mock import MagicMock
        from app.core.media import resolve_media_source

        blocked_urls = (
            "http://127.0.0.1:8188/prompt",
            "http://localhost:8000/api/v1/system/health",
            "http://169.254.169.254/computeMetadata/v1/",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://[::1]:8188/system_stats",
            "http://10.0.0.8/private.png",
            "http://[::ffff:127.0.0.1]/loopback.png",
            "http://user:pass@93.184.216.34/secret.png",
        )
        with patch("app.core.media.requests.get") as mock_get:
            for bad_url in blocked_urls:
                with self.subTest(url=bad_url), self.assertRaises(GatewayError) as ctx:
                    resolve_media_source(bad_url, ".png")
                self.assertEqual(ctx.exception.code, "invalid_media_url")
            mock_get.assert_not_called()

        # 公网地址 302 跳转至 GCP 元数据服务时必须在第二跳阻断
        redirect_resp = MagicMock(status_code=302, headers={"location": "http://169.254.169.254/latest"})
        with (
            patch("app.core.media.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
            patch("app.core.media.requests.get", return_value=redirect_resp) as mock_get,
        ):
            with self.assertRaises(GatewayError) as ctx:
                resolve_media_source("https://media.example.com/start.png", ".png")
            self.assertEqual(ctx.exception.code, "invalid_media_url")
            self.assertEqual(mock_get.call_count, 1)
            self.assertFalse(mock_get.call_args.kwargs["allow_redirects"])
            redirect_resp.close.assert_called_once()

        # 合法公网地址正常流式下载
        ok_resp = MagicMock(status_code=200, headers={"content-type": "image/png"})
        ok_resp.iter_content.return_value = [b"\x89PNG\r\n\x1a\nOK"]
        with (
            patch("app.core.media.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
            patch("app.core.media.requests.get", return_value=ok_resp) as mock_get,
        ):
            saved = Path(resolve_media_source("https://media.example.com/ok.png", ".png"))
            try:
                self.assertTrue(saved.is_file())
                self.assertEqual(saved.read_bytes(), b"\x89PNG\r\n\x1a\nOK")
                self.assertEqual(mock_get.call_args.kwargs["headers"]["User-Agent"], "AI-Studio-Gateway/5.0")
            finally:
                saved.unlink(missing_ok=True)

    def test_18_unexpected_error_response_is_sanitized(self):
        from fastapi import FastAPI
        from app.errors import register_exception_handlers

        mini = FastAPI()
        register_exception_handlers(mini)

        @mini.get("/boom")
        async def boom():
            raise RuntimeError("internal-secret-diagnostic-detail")

        with TestClient(mini, raise_server_exceptions=False) as client:
            resp = client.get("/boom")
            self.assertEqual(resp.status_code, 500)
            body = resp.json()
            self.assertEqual(body["error"]["code"], "internal_error")
            self.assertIsNone(body["error"]["details"])
            self.assertNotIn("internal-secret-diagnostic-detail", resp.text)
