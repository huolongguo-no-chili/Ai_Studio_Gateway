"""Checkpoint mounted Drive files on the SSD. Only the parent publishes the model manifest."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

from app.core import mountinfo

CHUNK = 16 * 1024**2
CHECKPOINT_BYTES = 256 * 1024**2
MANIFEST = ".manifest.json"
LEGACY_MANIFEST = ".gateway-manifest.json"
_STOP_EVENT = threading.Event()


def safe_relative(name):
    p = PurePosixPath(name)
    if (
        not p.parts
        or p.is_absolute()
        or ".." in p.parts
        or "\\" in name
        or ":" in name
        or p.as_posix() != name
        or any(
            part.startswith(".gateway-")
            or part in (MANIFEST, MANIFEST + ".tmp")
            or part.endswith((".part", ".part.meta", ".part.meta.tmp"))
            for part in p.parts
        )
    ):
        raise ValueError(f"非法模型相对路径 {name!r}")
    return p


def sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_json(path, value):
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    with tmp.open("x", encoding="utf8") as out:
        json.dump(value, out, ensure_ascii=False, separators=(",", ":"))
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)
    sync_dir(path.parent)


def fingerprint(path):
    s = path.stat()
    return [s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino, s.st_ctime_ns]


def read_json(path):
    if path.is_symlink():
        return {}
    try:
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _check_mount(path, mounts):
    if mountinfo.has_mount(path, mounts):
        raise ValueError(f"模型目录含挂载点 {path}")


def walk_files(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"模型目录不可读 {root}")

    def fail(error):
        raise error

    mounts = mountinfo.read_mounts()
    for directory, dirs, files in os.walk(root, onerror=fail):
        folder = Path(directory)
        for name in dirs + files:
            path = folder / name
            if path.is_symlink():
                raise ValueError(f"模型目录含软链接 {name}")
            _check_mount(path, mounts)
        for name in files:
            path = folder / name
            if not path.is_file():
                raise ValueError(f"非法模型文件 {path}")
            yield path.relative_to(root).as_posix(), path


def inventory(root, selected=None, observe=None):
    mounts = mountinfo.read_mounts() if selected else None
    pairs = ((name, root / name) for name in selected) if selected else walk_files(root)
    files = {}
    for name, path in pairs:
        relative = safe_relative(name)
        if selected:
            entry = root
            for part in relative.parts:
                entry = entry / part
                _check_mount(entry, mounts)
        if path.resolve() != root / relative or not path.is_file():
            raise ValueError(f"模型文件缺失或链接越界 {name}")
        if observe:
            observe(name, len(files))
        st = path.stat()
        files[name] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
    return files


def checkpoint_offset(part, record, source):
    if record.get("source") != source or not part.is_file():
        return 0
    st = part.stat()
    offset = record.get("offset")
    if (
        record.get("file_id") != [st.st_dev, st.st_ino]
        or type(offset) is not int
        or not 0 <= offset <= min(st.st_size, source["size"])
    ):
        return 0
    if offset:
        count = record.get("last_block_size", 0)
        if type(count) is not int or not 0 < count <= min(CHUNK, offset):
            return 0
        with part.open("rb") as stream:
            stream.seek(offset - count)
            if zlib.crc32(stream.read(count)) != record.get("last_block_crc"):
                return 0
    return offset


def transfer(cfg, origin, emit, reserve, window=None):
    if window is None:
        window = contextlib.nullcontext
    stage, target = Path(cfg["stage"]), Path(cfg["local"])
    target.mkdir(exist_ok=True, parents=True)

    def scan(phase):
        def observe(name, count):
            emit(
                dict(
                    phase=phase,
                    current_file=name,
                    scanned_files=count,
                    speed_mb_s=0,
                    eta_sec=None,
                    message=f"{phase} · {name}",
                )
            )

        with window(1):
            return inventory(origin, cfg["selected"], observe)

    files = scan("扫描云盘")
    if not files or not set(cfg["required"]).issubset(files):
        raise ValueError("源端缺少必需文件")
    if cfg["model"] in ("hy_mt3", "qwen3_asr", "qwen3_aligner") and not any(
        p.endswith((".safetensors", ".bin", ".pt")) for p in files
    ):
        raise ValueError("源端缺少模型权重分片")

    for name, entry in files.items():
        if (name in cfg["required"] or name.endswith((".safetensors", ".bin", ".pt", ".ckpt"))) and not entry[
            "size"
        ]:
            raise ValueError(f"必需的权重或配置为空 {name}")

    # The pending manifest also covers an interruption just before the parent's commit.
    previous = read_json(target / MANIFEST).get("files", {})
    pending = read_json(stage / MANIFEST).get("files", {})
    manifest, jobs = {}, []
    total = sum(item["size"] for item in files.values())
    done = received = 0
    lock = threading.Lock()
    failed = threading.Event()
    samples = []

    def report(phase, name):
        now = time.monotonic()
        if not samples or now - samples[-1][0] >= 0.2:
            samples.append((now, received))
        while len(samples) > 1 and now - samples[1][0] >= 5:
            samples.pop(0)
        rate = (received - samples[0][1]) / max(0.001, now - samples[0][0])
        emit(
            dict(
                phase=phase,
                current_file=name,
                total_files=len(files),
                done_files=len(manifest),
                verified_files=len(manifest),
                committed_bytes=done,
                received_bytes=received,
                written_bytes=received,
                total_bytes=total,
                total_gb=total / 1024**3,
                copied_gb=done / 1024**3,
                progress_pct=min(99.9, done * 100 / max(total, 1)),
                speed_mb_s=rate / 1e6,
                eta_sec=(total - done) / rate if rate else None,
                message=f"{phase} · {name}",
            )
        )

    for name, source in sorted(files.items(), key=lambda pair: -pair[1]["size"]):
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        meta = dest.with_name(dest.name + ".part.meta")
        record = read_json(meta)
        # Only the previous publication or this transfer's atomic completion can vouch for a file.
        stamp = fingerprint(dest) if dest.is_file() else None
        if (
            stamp
            and not part.exists()
            and record.get("offset") == source["size"]
            and record.get("file_id") == stamp[2:4]
        ):
            # Interrupted between the atomic rename and writing the completion receipt.
            if source["size"] and checkpoint_offset(dest, record, source) == source["size"]:
                record["complete"] = {**source, "fingerprint": stamp}
        for old in (record.get("complete", {}), pending.get(name, {}), previous.get(name, {})):
            if stamp and all(old.get(k) == v for k, v in source.items()) and old.get("fingerprint") == stamp:
                manifest[name] = old
                done += source["size"]
                break
        else:
            if part.exists() and (not part.is_file() or part.stat().st_nlink != 1):
                raise ValueError(f"非法断点文件 {name}")
            offset = checkpoint_offset(part, record, source)
            if part.exists() and part.stat().st_size != offset:
                with part.open("r+b") as out:
                    out.truncate(offset)
            done += offset
            jobs.append((name, dest, part, meta, source, offset))

    reserve(total - done)
    report("传输", "")

    def copy_file(job):
        nonlocal done, received
        name, dest, part, meta, source, offset = job
        src = origin / name
        size = source["size"]
        uncommitted = 0
        last_buf = b""

        def save_checkpoint(out_fh, force=False):
            nonlocal uncommitted
            if not uncommitted:
                return
            if not force and uncommitted < max(CHUNK, CHECKPOINT_BYTES):
                return
            out_fh.flush()
            os.fsync(out_fh.fileno())
            st = os.fstat(out_fh.fileno())
            atomic_json(
                meta,
                dict(
                    source=source,
                    offset=offset,
                    file_id=[st.st_dev, st.st_ino],
                    last_block_size=len(last_buf),
                    last_block_crc=zlib.crc32(last_buf),
                ),
            )
            uncommitted = 0

        # Reopen and seek only on a transient FUSE error. Checkpoint metadata flushes periodically or on stop.
        with part.open("r+b" if part.exists() else "w+b") as out:
            out.truncate(offset)
            out.seek(offset)
            try:
                for attempt in range(3):
                    try:
                        with src.open("rb") as inp:
                            stat = os.fstat(inp.fileno())
                            if (stat.st_size, stat.st_mtime_ns) != (size, source["mtime_ns"]):
                                raise ValueError(f"传输期间源文件已更新 {name}")
                            inp.seek(offset)
                            while offset < size:
                                if failed.is_set() or _STOP_EVENT.is_set():
                                    return
                                count = min(CHUNK, size - offset)
                                buf = inp.read(count)
                                if len(buf) != count:
                                    raise IOError(f"云盘短读 {name}")
                                out.seek(offset)
                                if out.write(buf) != count:
                                    raise IOError(f"SSD 写入不足 {name}")
                                last_buf = buf
                                offset += count
                                uncommitted += count
                                save_checkpoint(out, force=(offset >= size))
                                with lock:
                                    done += count
                                    received += count
                                    report("传输", name)
                        break
                    except OSError:
                        if attempt == 2:
                            raise
                        time.sleep(2**attempt)
            finally:
                with contextlib.suppress(OSError):
                    save_checkpoint(out, force=True)
            out.flush()
            os.fsync(out.fileno())
        if part.stat().st_size != size:
            raise IOError(f"SSD 文件大小不符 {name}")
        os.replace(part, dest)
        entry = dict(**source, fingerprint=fingerprint(dest))
        atomic_json(meta, dict(complete=entry))
        with lock:
            manifest[name] = entry
            report("核验", name)

    def copy(job):
        if not (failed.is_set() or _STOP_EVENT.is_set()):
            try:
                copy_file(job)
            except Exception:
                failed.set()
                raise

    if jobs:
        with window(min(cfg["streams"], len(jobs))) as streams, ThreadPoolExecutor(streams) as pool:
            for _ in pool.map(copy, jobs):
                pass
    if _STOP_EVENT.is_set():
        raise InterruptedError("收到停止信号")
    if scan("复核云盘") != files:
        raise ValueError("传输期间云盘文件集合或版本已变化，请重试")

    # The manifest owns published files. Completion receipts also own files finished by an interrupted sync.
    local = dict(walk_files(target))
    sidecars = {name for name in local if name.endswith((".part", ".part.meta", ".part.meta.tmp"))}
    obsolete = set(local) - files.keys() - sidecars - {MANIFEST}
    for name in obsolete:
        receipt = read_json(target / (name + ".part.meta")).get("complete", {})
        if (
            name not in previous
            and name not in pending
            and receipt.get("fingerprint") != fingerprint(local[name])
        ):
            raise ValueError(f"本地含未登记文件，请手动清理缓存 {name}")
    for name in obsolete:
        local[name].unlink()
    for name, item in manifest.items():
        dest = target / name
        if fingerprint(dest) != item["fingerprint"]:
            raise ValueError(f"已完成文件在发布前变化 {name}")
        if name.endswith(".index.json"):
            # FLUX.3 Klein 使用根目录单文件 model.safetensors 加载 DiT，transformer/ 目录仅提供 config.json，
            # 忽略该子目录可能残留的分片索引；text_encoder 等实际分片索引仍严格校验。
            if (
                cfg["model"] == "flux3_klein"
                and "model.safetensors" in files
                and PurePosixPath(name).parts[:1] == ("transformer",)
            ):
                continue
            mapping = json.loads(dest.read_text(encoding="utf8")).get("weight_map")
            if not isinstance(mapping, dict) or not mapping:
                raise ValueError(f"分片索引缺少权重映射 {name}")
            for shard in set(mapping.values()):
                if str(PurePosixPath(name).parent / safe_relative(shard)) not in files:
                    raise ValueError(f"索引缺少权重分片 {shard}")
    atomic_json(
        stage / MANIFEST,
        dict(format=2, model=cfg["model"], op_id=cfg.get("op_id"), files=manifest, verified_at=time.time()),
    )
    for name in sidecars:
        local[name].unlink()
    report("待发布", "")


def main():
    _STOP_EVENT.clear()

    def _handle_term(_signum, _frame):
        _STOP_EVENT.set()

    with contextlib.suppress(ValueError, OSError):
        signal.signal(signal.SIGTERM, _handle_term)

    cfg = json.loads(sys.stdin.readline())

    def emit(value):
        print(json.dumps(value, ensure_ascii=True), flush=True)

    def reserve(amount):
        emit({"reserve": amount})
        if sys.stdin.readline().strip() != "ok":
            raise IOError("本地 SSD 空间预留不足")

    try:
        root = Path(cfg["stage"]).parent.resolve()
        origin = Path(cfg["source"]).resolve()
        if origin.is_relative_to(root) or root.is_relative_to(origin):
            raise ValueError("缓存与源目录重叠")

        @contextlib.contextmanager
        def window(limit):
            emit({"streams": limit})
            count = int(sys.stdin.readline())
            try:
                yield count
            finally:
                emit({"release_streams": count})

        transfer(cfg, origin, emit, reserve, window)
    except Exception as exc:
        emit({"error": str(exc)})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
