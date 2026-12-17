"""Exercise Colab supervision decisions using local fixtures only."""

import contextlib
import io
import os
from pathlib import Path
import signal
import tempfile
import unittest
from unittest.mock import Mock, patch

from app.config import Settings
from app.core.local_access import child_environment, configure_local_key
from scripts import colab_runtime as runtime


class CredentialTests(unittest.TestCase):
    def test_auxiliary_processes_cannot_inherit_gateway_credentials(self):
        with patch.dict(os.environ, API_KEY="x" * 40, DATABASE_URL="runtime", DATABASE_DIRECT_URL="admin",
                        AI_STUDIO_BOOT_ID="test-boot"):
            env = child_environment()
            self.assertEqual(env["AI_STUDIO_BOOT_ID"], "test-boot")
            self.assertTrue({"API_KEY", "DATABASE_URL", "DATABASE_DIRECT_URL"}.isdisjoint(env))
            direct = "postgresql://fixture.invalid/migration"
            with patch.object(runtime.subprocess, "run") as run:
                runtime._ensure_db_migrated({"DATABASE_DIRECT_URL": direct})
                run.assert_called_once()
                migration = run.call_args.kwargs["env"]
                self.assertEqual(migration["DATABASE_DIRECT_URL"], direct)
                self.assertTrue({"API_KEY", "DATABASE_URL"}.isdisjoint(migration))
            self.assertEqual(os.environ["DATABASE_URL"], "runtime")

    def test_public_or_malformed_keys_are_rejected_without_echoing(self):
        template = "your-" + str(32) + "-chars-minimum-admin-api-key"
        for invalid in ("short", template, template.upper(), " " * 40, "x" * 32 + "\nheader", "非" * 40):
            with patch.dict(os.environ, API_KEY=invalid):
                for load in (Settings, runtime._runtime_key, lambda: configure_local_key("127.0.0.1")):
                    with self.assertRaises(ValueError) as exc:
                        load()
                    self.assertNotIn(invalid, str(exc.exception))

    def test_generated_key_is_private_reused_and_checked_on_read(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(runtime, "STATE", Path(folder)),
            patch.dict(os.environ, API_KEY=""),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            with self.assertRaises(FileNotFoundError):
                runtime._runtime_key()
            generated = runtime._runtime_key(provision=True)
            self.assertGreaterEqual(len(generated), 32)
            self.assertEqual(runtime._runtime_key(), generated)
            self.assertEqual(runtime._runtime_key(provision=True), generated)
            self.assertNotIn(generated, output.getvalue())
            (Path(folder) / "admin.key").write_text("short", encoding="utf-8")
            with self.assertRaises(ValueError):
                runtime._runtime_key(provision=True)
            with self.assertRaises(ValueError):
                runtime._runtime_key()


class RuntimeOwnershipTests(unittest.TestCase):
    def test_local_and_public_readiness_require_current_boot_and_healthy_ping(self):
        proc = Mock()
        proc.poll.return_value = None
        rec = {"boot": "new", "commit": "abc"}
        for base in ("http://127.0.0.1:8000", "https://fixture.invalid"):
            with self.subTest(base=base):
                replies = [Mock(), Mock(), Mock()]
                for reply, identity in zip(replies, (("old", "ok"), ("new", "starting"), ("new", "ok"))):
                    reply.json.return_value = dict(boot_id=identity[0], status=identity[1])
                with (
                    patch.object(runtime.requests, "get", side_effect=replies) as get,
                    patch.object(runtime.time, "sleep"),
                ):
                    runtime.wait_ready(proc, rec, base, 3)
                self.assertEqual(get.call_count, 3)
                self.assertEqual(get.call_args.args, (base + "/api/v1/system/health/ping",))
                self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_shutdown_skips_reused_pid_and_caller_process_group(self):
        with contextlib.ExitStack() as stack:
            target = 54321
            stack.enter_context(patch.object(runtime, "members", side_effect=[{target: (target, 19)}, {}]))
            stack.enter_context(patch.object(os, "getpgrp", return_value=417, create=True))
            stack.enter_context(patch.object(os, "pidfd_open", return_value=98, create=True))
            close = stack.enter_context(patch.object(os, "close"))
            send = stack.enter_context(patch.object(signal, "pidfd_send_signal", create=True))
            stack.enter_context(patch.object(signal, "SIGKILL", 9, create=True))
            stack.enter_context(patch.object(runtime, "identity", return_value=(target, 20)))
            runtime.stop(dict(boot="old"))
            send.assert_not_called()
            close.assert_called_once_with(98)

        with (
            patch.object(runtime, "members", return_value={54321: (417, 22)}),
            patch.object(os, "getpgrp", return_value=417, create=True),
            patch.object(signal, "SIGKILL", 9, create=True),
        ):
            with self.assertRaisesRegex(RuntimeError, "归属"):
                runtime.stop(dict(boot="old"))

    def test_failed_tunnel_is_never_reported_ready(self):
        proc = Mock(returncode=12)
        proc.poll.return_value = 12
        with patch.object(runtime.requests, "get") as get, self.assertRaisesRegex(RuntimeError, "提前退出"):
            runtime.wait_ready(proc, {"boot": "new", "commit": "abc"}, "https://fixture.invalid", 2)
        get.assert_not_called()
