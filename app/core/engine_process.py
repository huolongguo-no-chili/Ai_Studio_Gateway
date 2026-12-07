"""Request-owned subprocess with bounded waits and acknowledged termination."""

import subprocess
import time

from app.workers.owned_process import owned_command

from app.core.task_manager import task_manager
from app.errors import GatewayError


def run_media_command(command, task_id, timeout):
    with subprocess.Popen(owned_command(command), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
        deadline = time.monotonic() + timeout
        try:
            while True:
                task_manager.check_cancelled(task_id)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise GatewayError("media_timeout", "媒体处理超时", status_code=504)
                try:
                    _, stderr = proc.communicate(timeout=min(0.25, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            if proc.returncode:
                raise GatewayError(
                    "media_processing_failed", stderr[-600:].decode(errors="replace"), status_code=500
                )
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
