"""Tie a Linux engine or transfer subprocess to the lifetime of its launching parent."""

import os
import sys


def owned_command(argv):
    if sys.platform.startswith("linux"):
        return [sys.executable, os.path.abspath(__file__), str(os.getpid()), *argv]
    return argv


if __name__ == "__main__":
    import ctypes
    import signal

    parent = int(sys.argv[1])
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_PDEATHSIG)")
    if os.getppid() != parent:
        sys.exit(1)
    os.execvp(sys.argv[2], sys.argv[2:])
