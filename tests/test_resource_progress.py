"""CPU-only regressions for disk cancellation and task-scoped progress."""

import asyncio
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from starlette.requests import Request

from app.config import settings
from app.core import model_cache
from app.core.model_cache import ModelDiskSyncManager
from app.core.vram_manager import VRAMManager
from app.routers import system
from app.schemas.common import DiskSyncRequest, DiskSyncStatus, TaskInfoResponse


def run_concurrently(*calls):
    barrier = Barrier(len(calls))
    futures = [Future() for _ in calls]

    def invoke(call, future):
        try:
            barrier.wait(timeout=3)
            future.set_result(call())
        except Exception as exc:
            future.set_exception(exc)

    for call, future in zip(calls, futures):
        Thread(target=invoke, args=(call, future), daemon=True).start()
    return [future.result(timeout=5) for future in futures]


class DiskCancellationTests(unittest.TestCase):
    def test_repeated_cancel_with_concurrent_health_and_models(self):
        manager = ModelDiskSyncManager()
        model = "minimax_h3"
        req = DiskSyncRequest(model=model)
        vram = VRAMManager()
        drive = {"disk_ready": False, "missing_files": [], "model_dir": "fixture"}
        with (
            patch.object(system, "disk_sync_manager", manager),
            patch("app.core.vram_manager.disk_sync_manager", manager),
            patch.object(system, "vram_manager", vram),
            patch.object(settings, "check_model_disk_status", return_value=drive),
            patch.object(manager, "needs_local_sync", return_value=False),
            patch("app.core.vram_manager._read_nvidia_smi_stats", return_value=None),
            patch("app.core.vram_manager._try_import_torch", return_value=None),
        ):
            for status in ("idle", "running", "cancelled", "succeeded", "failed"):
                with self.subTest(status=status):
                    if status != "idle":
                        manager._sync_states[model] = DiskSyncStatus(status=status).model_dump()
                        manager._cancel_events[model] = Event()

                    def cancel():
                        return asyncio.run(system.cancel_model_disk_sync(req))

                    a, b, health, models = run_concurrently(
                        cancel,
                        cancel,
                        lambda: asyncio.run(system.system_health(refresh=False)),
                        lambda: asyncio.run(system.list_models(refresh=False)),
                    )
                    self.assertEqual(a, b)
                    self.assertEqual(a["cancelled"], status == "running")
                    self.assertEqual(a["sync"]["status"], status)
                    self.assertEqual(health["disk_ops"].get(model, {"status": "idle"})["status"], status)
                    item = next(m for m in models["models"] if m.id == model)
                    self.assertEqual(item.disk_sync.status, status)
                    a["sync"]["message"] = "changed by caller"
                    self.assertNotEqual(manager.get_sync_state(model)["message"], "changed by caller")
                    if status == "running":
                        self.assertTrue(manager._cancel_events[model].is_set())

    def test_cancel_while_scanning_an_already_cached_file(self):
        manager = ModelDiskSyncManager()
        model = "hy_mt3"
        scanning, resume = Event(), Event()
        with TemporaryDirectory() as scratch:
            root = Path(scratch) / "cache"
            source = Path(scratch) / "source.bin"
            source.write_bytes(b"fixture")
            dest = root / model / source.name
            dest.parent.mkdir(parents=True)
            dest.write_bytes(source.read_bytes())

            original = model_cache.subprocess.Popen

            def spawn(*args, **kwargs):
                scanning.set()
                if not resume.wait(timeout=5):
                    raise TimeoutError("test worker not released")
                return original(*args, **kwargs)

            with (
                patch.object(model_cache, "get_cache_root", return_value=root),
                patch.object(model_cache.subprocess, "Popen", side_effect=spawn),
                patch(
                    "app.core.vram_manager.vram_manager.probe_model_state",
                    return_value={"in_ram": False, "in_vram": False},
                ),
            ):
                try:
                    manager.start_sync(model)
                    self.assertTrue(scanning.wait(timeout=2))
                    self.assertTrue(manager.cancel_sync(model)["cancelled"])
                finally:
                    resume.set()
                deadline = monotonic() + 3
                while manager.get_sync_state(model)["status"] == "running" and monotonic() < deadline:
                    sleep(0.01)
                self.assertEqual(manager.get_sync_state(model)["status"], "cancelled")
                self.assertEqual(dest.read_bytes(), source.read_bytes())


class TaskProgressTests(unittest.TestCase):
    def test_only_current_task_can_read_engine_progress(self):
        model = "hy_mt3"
        vram = VRAMManager()
        vram.register_model(model, lambda: None, lambda: None, state_probe=lambda: {"in_vram": True})
        request = Request({"type": "http", "scheme": "http", "path": "/", "headers": [(b"host", b"fixture")]})

        def record(task_id, **kwargs):
            return {"task_id": task_id, "model": model, "status": "running", "created_at": 0}

        def progress(task_id):
            payload = asyncio.run(system.get_task(task_id, request))
            return TaskInfoResponse.model_validate(payload).progress

        with (
            patch.object(system, "vram_manager", vram),
            patch.object(vram, "_ensure_local_disk_ready"),
            patch.object(system.task_manager, "get", side_effect=record),
        ):
            for current, other in (("first", "second"), ("second", "first")):
                with vram.acquire(model, task_id=current):
                    vram.set_stage("sampling", 37)
                    observation = progress(current)
                    self.assertGreater(observation.observed_at, 0)
                    self.assertEqual((observation.stage, observation.progress_pct), ("sampling", 37.0))
                    self.assertIsNone(progress(other))
                    vram.set_stage("encoding")
                    self.assertIsNone(progress(current).progress_pct)
                self.assertIsNone(progress(current))
