"""Exercise Colab supervision decisions using local fixtures only."""

import contextlib
import os
import signal
import unittest
from unittest.mock import Mock, patch

from scripts import colab_runtime as runtime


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
