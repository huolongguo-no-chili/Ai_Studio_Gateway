"""Read the Linux process's mount table for cache and transfer path checks."""

import os
import re
import sys
from pathlib import Path

_MOUNTINFO = Path("/proc/self/mountinfo")
MountTable = dict[Path, tuple[str, Path, str]]


def _mount_path(field: str) -> Path:
    return Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), field))


def read_mounts() -> MountTable | None:
    if sys.platform != "linux":
        return None

    records = {}
    with _MOUNTINFO.open(encoding=sys.getfilesystemencoding(), errors="surrogateescape", newline="\n") as table:
        for line in table:
            info, kind = line.split(" - ", 1)
            fields = info.split(" ")
            records[_mount_path(fields[4])] = (fields[2], _mount_path(fields[3]), kind.split(" ", 1)[0])
    if not records:
        raise OSError("Linux 挂载表为空，无法校验模型路径")
    return records


def has_mount(path: Path, mounts: MountTable | None, *, include_descendants: bool = False) -> bool:
    """On Linux the table includes file and directory bind mounts, even on the same device."""
    if mounts is None:
        return path.is_mount()
    # OverlayFS can report different devices for a regular file and its parent.
    path = Path(os.path.abspath(path))
    if include_descendants:
        return any(point.is_relative_to(path) for point in mounts)
    return path in mounts
