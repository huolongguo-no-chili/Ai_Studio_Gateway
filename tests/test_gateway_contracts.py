"""CPU-only end-to-end and fault-injection coverage for the manual gateway."""

import contextlib
import json
import os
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
from app.core import model_cache
from app.core.model_cache import ModelDiskSyncManager
from app.core.task_manager import TaskManager, TaskRecord, request_resources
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
        for mid, extra in (
            ("minimax_h3", {"managed_activation_bytes": 2 * gib}),
            ("flux3_klein", {"components": {"dit": {"cpu": 12 * gib}, "encoder": {"cpu": 8 * gib}}}),
        ):
            state = dict(device_bytes={"cpu": 30 * gib}, **extra)
            for total, allowed in ((22.5, True), (36, False)):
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
        lost = TaskRecord("lost", "hy_mt3")
        self.m._save(lost)
        other = TaskManager()
        try:
            other.open_ledger(self.root / "ledger")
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
        self.assertTrue(self.m._tasks[tid].cleanup_pending)
        self.assertTrue((settings.output_dir / f"clip_{tid}.wav").is_file())
        with self.assertRaises(GatewayError) as exc:
            self.m.delete(tid)
        self.assertEqual(exc.exception.code, "cleanup_pending")
        other = TaskManager()
        try:
            other.open_ledger(self.root / "ledger")
            self.assertFalse(other._tasks[tid].cleanup_pending)
            self.assertFalse((settings.tmp_dir / "tasks" / tid).exists())
        finally:
            other.shutdown()

    def test_cursor_with_equal_timestamps(self):
        for tid in ("b", "d", "a", "c"):
            self.m._tasks[tid] = TaskRecord(tid, "hy_mt3", created_at=123)
        first = self.m.list_tasks(active=True, limit=2)
        second = self.m.list_tasks(
            active=True, limit=2, cursor=(first[-1]["created_at"], first[-1]["task_id"])
        )
        self.assertEqual([r["task_id"] for r in first + second], ["d", "c", "b", "a"])


class RestTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, base_url="https://fixture.test")
        self.addCleanup(self.client.close)
        self.enterContext(patch.object(settings, "api_key", "private-test-key-just-for-this-session"))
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
        with patch.object(settings, "api_key", "rotated-session"):
            self.assertEqual(self.client.get(signed).status_code, 401)
            self.assertEqual(self.client.get("/api/v1/tasks").status_code, 401)
        with patch("app.auth.time.time", return_value=time.time() + 7205):
            self.assertEqual(self.client.get(signed).status_code, 401)

    def test_active_list_returns_all_and_explicit_pagination_still_works(self):
        from app.routers import system

        manager = TaskManager()
        self.addCleanup(manager.shutdown)
        for n in range(231):
            rec = TaskRecord(task_id=str(n), model="hy_mt3")
            manager._tasks[rec.task_id] = rec
        manager._tasks["0"].status = "succeeded"
        with patch.object(system, "task_manager", manager):

            def page(query):
                return self.client.get("/api/v1/tasks" + query, headers=self.headers).json()

            self.assertEqual(page("")["count"], 50)
            self.assertEqual(
                (page("?active=true")["count"], page("?active=true")["next_cursor"]), (230, None)
            )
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
