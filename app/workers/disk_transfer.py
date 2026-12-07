"""Resumable, unpublished SSD snapshot builder. Only the parent can publish it."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import random
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

from app.workers.owned_process import owned_command

CHUNK = 32 * 1024**2
MANIFEST = ".gateway-manifest.json"


def safe_relative(name):
    p = PurePosixPath(name)
    if (
        not p.parts
        or p.is_absolute()
        or ".." in p.parts
        or "\\" in name
        or ":" in name
        or p.as_posix() != name
        or p.parts[0].startswith(".gateway-")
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
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8") as out:
        json.dump(value, out, ensure_ascii=False, separators=(",", ":"))
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)
    sync_dir(path.parent)


def fingerprint(path):
    s = path.stat()
    return [s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino, s.st_ctime_ns]


def digest(path, algorithm="sha256", notify=None):
    h = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for buf in iter(lambda: stream.read(1024**2), b""):
            h.update(buf)
            if notify:
                notify(len(buf))
    return h.hexdigest()


def walk_files(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"模型目录不可读 {root}")

    def fail(error):
        raise error

    for directory, dirs, files in os.walk(root, onerror=fail):
        for name in dirs + files:
            if (Path(directory) / name).is_symlink() or (Path(directory) / name).is_mount():
                raise ValueError(f"模型目录含软链接 {name}")
        for name in files:
            path = Path(directory) / name
            if not path.is_file():
                raise ValueError(f"非法模型文件 {path}")
            yield path.relative_to(root).as_posix(), path


class FuseSource:
    def __init__(self, root, trusted=None):
        self.root = root
        self.trusted = trusted
        self.activity = lambda *args: None

    def inventory(self, selected):
        pairs = ((p, self.root / p) for p in selected) if selected else walk_files(self.root)
        items = {}
        for rel, path in pairs:
            if path.resolve() != self.root.resolve() / safe_relative(rel) or not path.is_file():
                raise ValueError(f"缺少权重或链接越界 {rel}")
            stamp = fingerprint(path)
            if self.trusted is None:
                checksum = digest(path, notify=lambda size: self.activity("扫描并复核源摘要", rel, size))
            else:
                record = self.trusted.get(rel, {})
                checksum = record.get("sha256", "")
                if (
                    record.get("size") != stamp[0]
                    or len(checksum) != 64
                    or any(c not in "0123456789abcdef" for c in checksum)
                ):
                    raise ValueError(f"受信发布清单与源文件不符 {rel}")
            if fingerprint(path) != stamp:
                raise IOError(f"扫描期间源文件变化 {rel}")
            items[rel] = dict(size=stamp[0], version=stamp, checksum=checksum, algorithm="sha256")
        if self.trusted is not None and items.keys() != self.trusted.keys():
            raise ValueError("受信发布清单与实际文件集合不符")
        return items

    def read(self, rel, item, offset, size):
        self.verify(rel, item)
        with (self.root / rel).open("rb") as inp:
            inp.seek(offset)
            return inp.read(size)

    def verify(self, rel, item):
        if fingerprint(self.root / rel) != item["version"]:
            raise IOError(f"源文件已更换 {rel}")


class DriveSource:
    url = "https://www.googleapis.com/drive/v3/files"

    def __init__(self, folder):
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/drive.readonly"])
        self.session = AuthorizedSession(creds)
        self.folder = folder
        self.activity = lambda *args: None

    def get(self, url, **kwargs):
        import requests

        for attempt in range(5):
            try:
                r = self.session.get(url, timeout=(10, 45), **kwargs)
            except (requests.ConnectionError, requests.Timeout):
                if attempt == 4:
                    raise
                time.sleep(2**attempt + random.random())
                continue
            if r.ok:
                return r
            retry = r.status_code in (429, 500, 502, 503, 504) or (
                r.status_code == 403
                and any(
                    reason in r.text
                    for reason in ("rateLimitExceeded", "userRateLimitExceeded", "sharingRateLimitExceeded")
                )
            )
            if not retry or attempt == 4:
                r.raise_for_status()
            delay = r.headers.get("Retry-After", "")
            self.activity("等待 Drive 重试", "HTTP " + str(r.status_code), 0)
            r.close()
            time.sleep(min(60, int(delay) if delay.isdigit() else 2**attempt + random.random()))
        raise IOError("Drive 重试耗尽")

    def inventory(self, selected):
        items = {}

        def visit(folder, prefix):
            token = None
            while True:
                data = self.get(
                    self.url,
                    params={
                        "q": f"'{folder}' in parents and trashed=false",
                        "fields": "nextPageToken,files(id,name,mimeType,size,version,md5Checksum,sha256Checksum)",
                        "supportsAllDrives": "true",
                        "includeItemsFromAllDrives": "true",
                        "pageSize": 1000,
                        "pageToken": token,
                    },
                ).json()
                for obj in data["files"]:
                    if "/" in obj["name"]:
                        raise ValueError("Drive 文件名不能包含斜杠")
                    rel = str(safe_relative(prefix + obj["name"]))
                    if obj["mimeType"] == "application/vnd.google-apps.folder":
                        if not selected or any(x.startswith(rel + "/") for x in selected):
                            visit(obj["id"], rel + "/")
                    elif not selected or rel in selected:
                        if rel in items:
                            raise ValueError(f"Drive 路径重名 {rel}")
                        alg = "sha256" if obj.get("sha256Checksum") else "md5"
                        items[rel] = dict(
                            size=int(obj["size"]),
                            version=obj["version"],
                            id=obj["id"],
                            checksum=obj[alg + "Checksum"],
                            algorithm=alg,
                        )
                token = data.get("nextPageToken")
                if not token:
                    break

        visit(self.folder, "")
        return items

    def read(self, rel, item, offset, size):
        end = offset + size - 1
        with self.get(
            self.url + "/" + item["id"],
            params={"alt": "media", "supportsAllDrives": "true"},
            headers={"Range": f"bytes={offset}-{end}", "Accept-Encoding": "identity"},
            stream=True,
        ) as r:
            if (
                r.status_code != 206
                or r.headers.get("Content-Range") != f"bytes {offset}-{end}/{item['size']}"
            ):
                raise IOError("Drive 未返回要求的 Range")
            from urllib3.exceptions import HTTPError

            try:
                return r.raw.read(size + 1)
            except HTTPError as exc:
                raise IOError(f"Drive 分块读取中断 {rel}") from exc

    def verify(self, rel, item):
        meta = self.get(
            self.url + "/" + item["id"], params={"fields": "version,size", "supportsAllDrives": "true"}
        ).json()
        if meta["version"] != item["version"] or int(meta["size"]) != item["size"]:
            raise IOError(f"Drive 版本变化 {rel}")


class RcloneSource:
    def __init__(self, remote):
        self.remote = remote.rstrip("/")

    def inventory(self, selected):
        rows = json.loads(
            subprocess.check_output(
                owned_command(["rclone", "lsjson", self.remote, "--recursive", "--files-only", "--hash"]),
                timeout=300,
            )
        )
        items = {}
        for row in rows:
            rel = str(safe_relative(row["Path"]))
            if selected and rel not in selected:
                continue
            if rel in items:
                raise ValueError(f"源文件重名 {rel}")
            sums = {k.lower(): v for k, v in row["Hashes"].items() if v}
            alg = next(k for k in ("sha256", "md5", "sha1") if k in sums)
            items[rel] = dict(
                size=row["Size"], version=[row.get("ID"), row["ModTime"]], checksum=sums[alg], algorithm=alg
            )
        return items

    def read(self, rel, item, offset, size):
        return subprocess.check_output(
            owned_command(
                [
                    "rclone",
                    "cat",
                    self.remote + "/" + rel,
                    "--offset",
                    str(offset),
                    "--count",
                    str(size),
                    "--retries",
                    "3",
                    "--timeout",
                    "45s",
                ]
            ),
            timeout=180,
        )

    def verify(self, rel, item):
        row = json.loads(
            subprocess.check_output(
                owned_command(["rclone", "lsjson", self.remote + "/" + rel, "--stat", "--hash"]), timeout=90
            )
        )
        hashes = {k.lower(): v for k, v in row.get("Hashes", {}).items()}
        if [row.get("ID"), row["ModTime"]] != item["version"] or hashes.get(item["algorithm"]) != item[
            "checksum"
        ]:
            raise IOError(f"rclone 源版本已变化 {rel}")


def transfer(cfg, source, emit, reserve, window=None):
    if window is None:
        window = lambda limit: contextlib.nullcontext(limit)
    activity_time = 0
    activity_bytes = 0

    def activity(phase, rel, size):
        nonlocal activity_time, activity_bytes
        activity_bytes += size
        now = time.monotonic()
        if now - activity_time >= 0.75 or size == 0:
            emit(
                dict(phase=phase, current_file=rel, message=f"{phase} · {rel}", scanned_bytes=activity_bytes)
            )
            activity_time = now

    source.activity = activity
    stage = Path(cfg["stage"])
    payload, chunks = stage / "payload", stage / "chunks"
    for folder in (payload, chunks):
        folder.mkdir(exist_ok=True)
    with window(1):
        files = source.inventory(cfg["selected"])
    if not files or not set(cfg["required"]).issubset(files):
        raise ValueError("源端缺少必需文件")
    if cfg["model"] in ("hy_mt3", "qwen3_asr", "qwen3_aligner") and not any(
        p.endswith((".safetensors", ".bin", ".pt")) for p in files
    ):
        raise ValueError("源端缺少模型权重分片")
    total = sum(v["size"] for v in files.values())
    for rel, path in list(walk_files(payload)):
        if rel not in files:
            path.unlink()
    existing = Path(cfg["local"])
    lock = threading.Lock()
    done_bytes = new_bytes = written_bytes = done_files = verified_files = 0
    remaining = {}
    started = time.monotonic()
    manifest, jobs = {}, []
    samples = [(started, 0)]

    def report(phase, rel):
        now = time.monotonic()
        while len(samples) > 1 and now - samples[1][0] > 6:
            samples.pop(0)
        rate = (new_bytes - samples[0][1]) / max(0.001, now - samples[0][0]) if phase == "传输" else 0
        samples.append((now, new_bytes))
        emit(
            dict(
                phase=phase,
                current_file=rel,
                total_files=len(files),
                done_files=done_files,
                total_gb=total / 1024**3,
                copied_gb=done_bytes / 1024**3,
                committed_bytes=done_bytes,
                received_bytes=new_bytes,
                written_bytes=written_bytes,
                total_bytes=total,
                verified_files=verified_files,
                speed_mb_s=rate / 1e6,
                eta_sec=(total - done_bytes) / rate if rate else None,
                progress_pct=min(99.9, 100 * done_bytes / max(1, total)),
                message=f"{phase} · {rel}",
            )
        )

    for rel, item in sorted(files.items(), key=lambda pair: -pair[1]["size"]):
        safe_relative(rel)
        dest = payload / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        old = existing / rel
        verified_old = None
        if not dest.exists() and old.is_file() and old.resolve() == existing.resolve() / rel:
            if (
                old.stat().st_size == item["size"]
                and digest(old, item["algorithm"], lambda size: activity("复核已有 SSD", rel, size))
                == item["checksum"]
            ):
                verified_old = old
        if (
            dest.is_file()
            and dest.stat().st_size == item["size"]
            and digest(dest, item["algorithm"], lambda size: activity("校验断点", rel, size))
            == item["checksum"]
        ):
            done_bytes += item["size"]
            done_files += 1
            continue
        journal = chunks / hashlib.sha256(rel.encode()).hexdigest()
        journal.mkdir(exist_ok=True)
        identity = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
        if dest.is_file() and dest.stat().st_nlink > 1:
            dest.unlink()
        dest.touch(exist_ok=True)
        pending_blocks = 0
        for offset in range(0, item["size"], CHUNK):
            size = min(CHUNK, item["size"] - offset)
            mark = journal / f"{identity}.{offset}.json"
            if mark.is_file():
                with dest.open("rb") as inp:
                    inp.seek(offset)
                    buf = inp.read(size)
                activity("校验断点", rel, len(buf))
                try:
                    recorded = json.loads(mark.read_text())
                except (OSError, ValueError):
                    recorded = None
                if len(buf) == size and hashlib.sha256(buf).hexdigest() == recorded:
                    done_bytes += size
                    continue
            pending_blocks += 1
            jobs.append((rel, item, dest, offset, size, mark, verified_old))
        remaining[rel] = pending_blocks
        if not pending_blocks:
            done_files += 1
        if dest.stat().st_size > item["size"]:
            with dest.open("r+b") as out:
                out.truncate(item["size"])
    reserve(sum(job[4] for job in jobs))
    report("传输", "")

    def copy(job):
        nonlocal done_bytes, new_bytes, written_bytes, done_files
        rel, item, dest, offset, size, mark, verified_old = job
        for attempt in range(3):
            try:
                if verified_old is not None:
                    with verified_old.open("rb") as inp:
                        inp.seek(offset)
                        buf = inp.read(size)
                else:
                    buf = source.read(rel, item, offset, size)
                if len(buf) != size:
                    raise IOError(f"源文件短读 {rel}")
                break
            except (OSError, TimeoutError, subprocess.SubprocessError):
                if attempt == 2:
                    raise
                time.sleep(2**attempt)
        with dest.open("r+b", buffering=0) as out:
            out.seek(offset)
            if out.write(buf) != size:
                raise IOError("SSD 写入不足")
            os.fsync(out.fileno())
        atomic_json(mark, hashlib.sha256(buf).hexdigest())
        with lock:
            done_bytes += size
            written_bytes += size
            remaining[rel] -= 1
            if not remaining[rel]:
                done_files += 1
            if verified_old is None:
                new_bytes += size
            report("传输", rel)

    with ThreadPoolExecutor(max_workers=cfg["streams"]) as pool:
        index = 0
        while index < len(jobs):
            with window(min(cfg["streams"], len(jobs) - index)) as count:
                for _ in pool.map(copy, jobs[index : index + count]):
                    pass
                index += count
    for rel, item in files.items():
        report("校验", rel)
        path = payload / rel
        if (
            path.stat().st_size != item["size"]
            or digest(path, item["algorithm"], lambda size: activity("校验 SSD", rel, size))
            != item["checksum"]
        ):
            path.unlink(missing_ok=True)
            journal = chunks / hashlib.sha256(rel.encode()).hexdigest()
            if journal.exists():
                shutil.rmtree(journal)
            raise IOError(f"完整性校验失败 {rel}")
        source.verify(rel, item)
        manifest[rel] = {**item, "fingerprint": fingerprint(path)}
        verified_files += 1
        if rel.endswith(".index.json"):
            for shard in set(json.loads(path.read_text(encoding="utf8")).get("weight_map", {}).values()):
                if str(PurePosixPath(rel).parent / safe_relative(shard)) not in files:
                    raise ValueError(f"索引缺少权重分片 {shard}")
    atomic_json(
        payload / MANIFEST, dict(format=1, model=cfg["model"], files=manifest, verified_at=time.time())
    )
    report("待发布", "")


def main():
    cfg = json.loads(sys.stdin.readline())

    def emit(value):
        print(json.dumps(value, ensure_ascii=True), flush=True)

    def reserve(amount):
        emit({"reserve": amount})
        if sys.stdin.readline().strip() != "ok":
            raise IOError("本地 SSD 空间预留不足")

    try:
        if cfg.get("drive_id"):
            source = DriveSource(cfg["drive_id"])
        elif cfg.get("remote"):
            source = RcloneSource(cfg["remote"])
        else:
            root = Path(cfg["stage"]).parent.resolve()
            origin = Path(cfg["source"]).resolve()
            if origin.is_relative_to(root) or root.is_relative_to(origin):
                raise ValueError("缓存与源目录重叠")
            trusted = None
            if cfg.get("trusted_manifest"):
                publication = json.loads(Path(cfg["trusted_manifest"]).read_text(encoding="utf8"))
                if (
                    publication.get("format") != 1
                    or publication.get("model") != cfg["model"]
                    or not isinstance(publication.get("files"), dict)
                ):
                    raise ValueError("受信发布清单与模型或版本不符")
                trusted = publication["files"]
            source = FuseSource(origin, trusted)

        @contextlib.contextmanager
        def window(limit):
            emit({"streams": limit})
            count = int(sys.stdin.readline())
            try:
                yield count
            finally:
                emit({"release_streams": count})

        transfer(cfg, source, emit, reserve, window)
    except Exception as exc:
        emit({"error": str(exc)})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
