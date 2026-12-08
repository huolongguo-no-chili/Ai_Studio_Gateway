"""CPU-only regressions for non-cancellable disk sync snapshots and task-scoped progress."""

import asyncio
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.requests import Request

from app.config import settings
from app.core import model_cache
from app.core.model_cache import ModelDiskSyncManager
from app.core.vram_manager import VRAMManager
from app.main import app
from app.routers import system
from app.schemas.common import DiskSyncStatus, TaskInfoResponse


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


class DiskNoMidFlightCancelTests(unittest.TestCase):
    def test_user_cancel_endpoint_is_removed_and_concurrent_snapshots_stay_isolated(self):
        manager = ModelDiskSyncManager()
        self.assertFalse(hasattr(manager, "cancel_sync"))

        with patch.object(settings, "api_key", "private-test-key-just-for-this-session"):
            client = TestClient(app, base_url="https://fixture.test")
            try:
                resp = client.post(
                    "/api/v1/system/disk/cancel",
                    headers={"X-API-Key": settings.api_key},
                    json={"model": "hy_mt3"},
                )
                self.assertEqual(resp.status_code, 404)
            finally:
                client.close()

        model = "minimax_h3"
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
            for st_val in ("idle", "running", "succeeded", "failed"):
                with self.subTest(status=st_val):
                    if st_val != "idle":
                        manager._sync_states[model] = DiskSyncStatus(status=st_val).model_dump()
                    h1, h2, m1, m2 = run_concurrently(
                        lambda: asyncio.run(system.system_health(refresh=False)),
                        lambda: asyncio.run(system.system_health(refresh=False)),
                        lambda: asyncio.run(system.list_models(refresh=False)),
                        lambda: asyncio.run(system.list_models(refresh=False)),
                    )
                    self.assertEqual(h1["disk_ops"].get(model, {"status": "idle"})["status"], st_val)
                    self.assertEqual(h2["disk_ops"].get(model, {"status": "idle"})["status"], st_val)
                    item = next(m for m in m1["models"] if m.id == model)
                    self.assertEqual(item.disk_sync.status, st_val)
                    snapshot_copy = manager.get_sync_state(model)
                    snapshot_copy["message"] = "mutated_by_caller"
                    self.assertNotEqual(manager.get_sync_state(model)["message"], "mutated_by_caller")

    def test_runtime_shutdown_cleanly_reclaims_inflight_transfer_worker(self):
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
                with manager.exclusive_runtime():
                    manager.start_sync(model)
                    self.assertTrue(scanning.wait(timeout=2))
                    for ev in manager._shutdown_events.values():
                        ev.set()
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
