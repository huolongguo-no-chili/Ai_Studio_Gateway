"""CPU-only end-to-end and fault-injection coverage for the manual gateway."""

import contextlib
import hashlib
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

    def test_verified_blocks_resume_and_bad_range_rejected(self):
        stage = self.root / "stage"
        stage.mkdir()
        cfg = dict(
            stage=str(stage),
            model=self.mid,
            required=["config.json"],
            local=str(self.cache),
            streams=1,
            selected=None,
        )
        src = transfer.FuseSource(self.src)
        original = src.read
        size = 0

        def cancel(*args):
            nonlocal size
            if size:
                raise InterruptedError()
            chunk = original(*args)
            size += len(chunk)
            return chunk

        with patch.object(transfer, "CHUNK", 3), patch.object(transfer.time, "sleep"):
            with patch.object(src, "read", side_effect=cancel), self.assertRaises(InterruptedError):
                transfer.transfer(cfg, src, lambda _: None, lambda _: None)
            rows = []
            transfer.transfer(cfg, src, rows.append, lambda _: None)
        self.assertLess(rows[-1]["received_bytes"], rows[-1]["total_bytes"])
        self.assertEqual((stage / "payload/model.safetensors").read_bytes(), b"original")
        from unittest.mock import MagicMock

        remote = object.__new__(transfer.DriveSource)
        reply = MagicMock()
        reply.__enter__.return_value = reply
        reply.status_code = 200
        with patch.object(remote, "get", return_value=reply), self.assertRaises(OSError):
            remote.read("f", {"id": "mock", "size": 6}, 1, 3)
        reply.raw.read.assert_not_called()

    def test_trusted_manifest_and_shutdown_lease(self):
        size = len(b"original")
        trusted = {"model.safetensors": dict(size=size, sha256=hashlib.sha256(b"original").hexdigest())}
        source = transfer.FuseSource(self.src, trusted)
        info = source.inventory(["model.safetensors"])
        self.assertEqual(info["model.safetensors"]["size"], size)
        with self.assertRaises(ValueError):
            source.inventory(None)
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


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp)
        self.enterContext(patch.object(settings, "tmp_dir", self.root / "tmp"))
        self.enterContext(patch.object(settings, "output_dir", self.root / "out"))
        self.enterContext(
            patch.object(vram_manager, "require_ready", side_effect=lambda mid, details=None: [mid])
        )
        self.enterContext(
            patch.object(vram_manager, "inference_budget", side_effect=lambda *args: contextlib.nullcontext())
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

    def test_scoped_range_session_rotation_and_minimal_ready(self):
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
            set(self.client.get("/api/v1/system/ready").json()), {"status", "commit", "boot_id", "version"}
        )
        self.assertEqual(self.client.post("/api/v1/system/session", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/tasks?active=true").status_code, 200)
        with patch.object(settings, "api_key", "rotated-session"):
            self.assertEqual(self.client.get(signed).status_code, 401)
            self.assertEqual(self.client.get("/api/v1/tasks").status_code, 401)
        with patch("app.auth.time.time", return_value=time.time() + 7205):
            self.assertEqual(self.client.get(signed).status_code, 401)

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

    def test_http_submission_publication_and_scoped_expiry(self):
        from urllib.parse import urlsplit, parse_qs
        from app.services.hy_mt3 import hy_mt3_service

        with TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            folder = Path(tmp)
            for key, choice in (("tmp_dir", folder / "tmp"), ("output_dir", folder / "out")):
                stack.enter_context(patch.object(settings, key, choice))
            stack.enter_context(patch.dict(os.environ, {"AI_STUDIO_LOCAL_CACHE_DIR": str(folder / "ssd")}))
            stack.enter_context(patch.object(vram_manager, "require_ready", return_value=["hy_mt3"]))
            stack.enter_context(
                patch.object(
                    vram_manager, "inference_budget", side_effect=lambda *args: contextlib.nullcontext()
                )
            )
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
                self.assertEqual(
                    client.post(endpoint, headers=self.headers, json=payload).json()["translated_text"],
                    "fixture",
                )
