"""Manual Drive -> SSD transfer, publication and model-cache leases."""

from __future__ import annotations

import contextlib
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter, deque
from pathlib import Path

from app.workers.owned_process import owned_command

from app.config import settings
from app.errors import GatewayError
from app.schemas.common import DiskSyncStatus
from app.workers.disk_transfer import (
    LEGACY_MANIFEST,
    inventory,
    read_json,
    MANIFEST,
    atomic_json,
    fingerprint,
    safe_relative,
    sync_dir,
    walk_files,
)

_IDLE_SYNC_STATE = DiskSyncStatus().model_dump()
_MIN_FREE_RESERVE_BYTES = 10 * 1024**3


def _mounts():
    table = Path("/proc/self/mountinfo")
    if not table.is_file():
        return {}

    def path(value):
        import re

        return Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), value))

    records = {}
    for line in table.read_text().splitlines():
        info, kind = line.split(" - ", 1)
        fields = info.split()
        records[path(fields[4])] = (fields[2], path(fields[3]), kind.split()[0])
    return records


def _backing(path, mounts):
    parent = max((p for p in mounts if path.is_relative_to(p)), key=lambda p: len(p.parts), default=None)
    if parent is None:
        return None, path, ""
    device, root, kind = mounts[parent]
    return device, root / path.relative_to(parent), kind


def get_cache_root():
    default = (
        Path("/content/model_cache")
        if Path("/content").is_dir() and os.name == "posix"
        else Path(tempfile.gettempdir()).resolve() / "ai-studio-model-cache"
    )
    raw = Path(os.environ.get("AI_STUDIO_LOCAL_CACHE_DIR", default)).absolute()
    root = raw.resolve()
    configured = settings.drive_dir.absolute()
    forbidden = [configured, Path("/content/drive").absolute()]
    if (
        root != raw
        or root == Path(root.anchor)
        or any(p.is_relative_to(root) for p in (Path.cwd(), Path.home()))
        or any(root.is_relative_to(p) or p.is_relative_to(root) for p in forbidden)
    ):
        raise GatewayError("unsafe_cache_root", "本地缓存目录与云盘、系统目录或软链接重叠", status_code=409)
    mounts = _mounts()
    device, actual, kind = _backing(root, mounts)
    remote_types = ("fuse", "nfs", "cifs", "9p")
    if kind.startswith(remote_types):
        raise GatewayError("unsafe_cache_root", "模型缓存必须位于本地文件系统", status_code=409)
    for src in forbidden:
        # Inspect local aliases only. Never stat a model on the remote mount for a health or inference request.
        src_device, src_path, fs = _backing(src, mounts)
        if fs.startswith(remote_types):
            continue
        resolved = src.resolve()
        src_device, src_path, fs = _backing(resolved, mounts)
        if src_device == device and (actual.is_relative_to(src_path) or src_path.is_relative_to(actual)):
            raise GatewayError("unsafe_cache_root", "云盘与缓存映射重叠", status_code=409)
    return root


def _child(root, name):
    if Path(name).name != name or name in (".", "..") or not name:
        raise ValueError("非法缓存目录名")
    path = root / name
    if path.resolve() != path or path.is_mount() or any(m.is_relative_to(path) for m in _mounts()):
        raise GatewayError("unsafe_cache_root", "缓存目标跨越软链接或挂载点", status_code=409)
    return path


def _remove(root, name):
    path = _child(root, name)
    if not path.exists():
        return 0
    size = 0
    for folder, dirs, names in os.walk(path):
        for sub in dirs:
            target = Path(folder) / sub
            if target.is_symlink() or target.is_mount():
                raise GatewayError("unsafe_cache_root", "缓存树中存在嵌套挂载或链接", status_code=409)
        size += sum((Path(folder) / n).lstat().st_size for n in names)
    shutil.rmtree(path)
    return size


class ModelDiskSyncManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)
        self._sync_states = {}
        self._cancel_events = {}
        self._users = Counter()
        self._writers = set()
        self._waiting = deque()
        self._streams = 4
        self._reserved = {}
        self._sources = {}
        self._refreshing = set()
        self._source_checks = {}
        self._manifest_cache = {}
        self._manifest_ttl = 30.0

    @contextlib.contextmanager
    def exclusive_runtime(self):
        root = get_cache_root()
        root.mkdir(parents=True, exist_ok=True)
        with _child(root, ".gateway.lock").open("a+b") as lock:
            try:
                if os.name == "posix":
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    import msvcrt

                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("本地 SSD 已由另一个网关实例管理") from exc
            try:
                yield
            finally:
                # Keep sole ownership of the SSD until every child has actually exited.
                with self._condition:
                    for event in self._cancel_events.values():
                        event.set()
                    self._condition.notify_all()
                    self._condition.wait_for(lambda: not self._writers)

    def recover(self):
        with self._lock:
            self._manifest_cache.clear()
        root = get_cache_root()
        if not root.exists():
            return
        for mid in settings.model_specs:
            backup = _child(root, ".gateway-old-" + mid)
            target = _child(root, mid)
            if backup.exists() and not target.exists():
                os.replace(backup, target)
                sync_dir(root)
            stage = _child(root, ".gateway-transfer-" + mid)
            legacy = target / LEGACY_MANIFEST
            if legacy.is_file() and not legacy.is_symlink():
                # Upgrade a published v1 snapshot using SSD evidence alone, including after a remount.
                if not (target / MANIFEST).exists():
                    old = self._validated_manifest(mid, target, LEGACY_MANIFEST, 1)
                    if old:
                        for item in old["files"].values():
                            version = item.get("version")
                            item["mtime_ns"] = (
                                version[1] if isinstance(version, list) and len(version) == 5 else None
                            )
                        atomic_json(target / MANIFEST, {**old, "format": 2})
                if (target / MANIFEST).is_file():
                    legacy.unlink()
            if stage.is_dir():
                claimed = read_json(stage / "operation.json").get("op_id")
                published = self._validated_manifest(mid, target, MANIFEST, 2) if claimed else None
                if published and published.get("op_id") == claimed:
                    # The manifest rename committed before the supervisor died. Finish on SSD alone.
                    _remove(root, stage.name)
                    sync_dir(root)
                    size = sum(item["size"] for item in published["files"].values())
                    count = len(published["files"])
                    self._sync_states[mid] = dict(
                        _IDLE_SYNC_STATE,
                        op_id=claimed,
                        status="succeeded",
                        phase="complete",
                        progress_pct=100,
                        committed_bytes=size,
                        total_bytes=size,
                        copied_gb=size / 1024**3,
                        total_gb=size / 1024**3,
                        verified_files=count,
                        done_files=count,
                        total_files=count,
                        message="已恢复完整 SSD 快照",
                    )
                    continue
                resume = stage / "progress.json"
                try:
                    raw = json.loads(resume.read_bytes()) if not resume.is_symlink() else {}
                except (OSError, ValueError):
                    raw = {}
                self._sync_states[mid] = {
                    **_IDLE_SYNC_STATE,
                    **raw,
                    "status": "cancelled",
                    "phase": "interrupted",
                    "speed_mb_s": 0,
                    "eta_sec": None,
                    "message": "上次传输已中断，可继续拉取或清理缓存",
                }

    def needs_local_sync(self, model_id):
        return True

    def invalidate_cache(self, model_id=None):
        with self._lock:
            if model_id:
                self._sources.pop(model_id, None)
                self._source_checks.pop(model_id, None)
                self._manifest_cache.pop(model_id, None)
            else:
                self._sources.clear()
                self._source_checks.clear()
                self._manifest_cache.clear()

    def source_status(self, mid, refresh=False):
        with self._lock:
            old = self._sources.get(mid, {})
            if (
                refresh
                and mid not in self._refreshing
                and time.monotonic() - self._source_checks.get(mid, -float("inf")) >= 60
            ):
                self._refreshing.add(mid)
                threading.Thread(target=self._refresh_source, args=(mid,), daemon=True).start()
            return dict(old)

    def _refresh_source(self, mid):
        try:
            snapshot = self._manifest(mid)
            spec = settings.model_specs[mid]
            data = dict(settings.check_model_disk_status(mid, force=True))
            if snapshot and data["disk_ready"]:
                listing = inventory(
                    spec.directory, spec.required_files if mid in ("minimax_h3", "bs_roformer") else None
                )
                previous = snapshot["files"]
                data["update_available"] = listing.keys() != previous.keys() or any(
                    any(previous[name].get(k) != v for k, v in source.items())
                    for name, source in listing.items()
                )
            with self._lock:
                self._sources[mid] = data
        except Exception as exc:
            with self._lock:
                self._sources[mid] = {"disk_ready": False, "error": str(exc)}
        finally:
            with self._lock:
                self._refreshing.discard(mid)
                self._source_checks[mid] = time.monotonic()

    @contextlib.contextmanager
    def hold(self, *models):
        with self._lock:
            if self._writers.intersection(models):
                raise GatewayError("disk_cache_busy", "模型缓存正在更新或清理", status_code=409)
            self._users.update(models)
        try:
            yield
        finally:
            with self._lock:
                self._users.subtract(models)

    def _claim(self, models):
        with self._lock:
            if any(mid in self._writers or self._users[mid] > 0 for mid in models):
                raise GatewayError("disk_cache_busy", "目标缓存正在使用", status_code=409)
            self._writers.update(models)
        try:
            from app.core.vram_manager import vram_manager

            for mid in models:
                s = vram_manager.probe_model_state(mid)
                if s["in_ram"] or s["in_vram"] or s.get("evidence_status", "verified") != "verified":
                    raise GatewayError(
                        "model_currently_loaded",
                        "请先手动卸载模型并确认物理位置",
                        status_code=409,
                        details={"model": mid},
                    )
        except BaseException:
            self._release(models)
            raise

    def _release(self, models):
        with self._condition:
            self._writers.difference_update(models)
            self._condition.notify_all()

    def get_sync_state(self, model_id):
        with self._lock:
            st = dict(self._sync_states.get(model_id, _IDLE_SYNC_STATE))
        if st["status"] == "running" and st.get("started_at"):
            st["elapsed_sec"] = round(time.time() - st["started_at"], 1)
            if time.time() - st.get("last_activity", st["started_at"]) > 5:
                st.update(speed_mb_s=0, eta_sec=None)
            st["heartbeat_at"] = time.time()
        return st

    def get_all_sync_states(self):
        with self._lock:
            keys = list(self._sync_states)
        return {mid: self.get_sync_state(mid) for mid in keys}

    def _manifest(self, mid, verify=False):
        root = get_cache_root()
        if _child(root, ".gateway-transfer-" + mid).exists():
            with self._lock:
                self._manifest_cache.pop(mid, None)
            return None
        target = _child(root, mid)
        manifest_path = target / MANIFEST
        try:
            if manifest_path.is_symlink() or not manifest_path.is_file():
                with self._lock:
                    self._manifest_cache.pop(mid, None)
                return None
            fp = fingerprint(manifest_path)
        except OSError:
            return None
        now = time.monotonic()
        if not verify:
            with self._lock:
                cached = self._manifest_cache.get(mid)
                if cached and cached[0] == root and cached[1] == fp and (now - cached[2]) < self._manifest_ttl:
                    return cached[3]
        validated = self._validated_manifest(mid, target, MANIFEST, 2)
        with self._lock:
            if validated is not None:
                self._manifest_cache[mid] = (root, fp, now, validated)
            else:
                self._manifest_cache.pop(mid, None)
        return validated

    def _validated_manifest(self, mid, target, filename, version):
        manifest = target / filename
        try:
            if manifest.is_symlink():
                return None
            data = json.loads(manifest.read_bytes())
            if data.get("model") != mid or data.get("format") != version:
                return None
            files = data["files"]
            if not files or not set(settings.model_specs[mid].required_files).issubset(files):
                return None
            actual = {name for name, _ in walk_files(target) if name != filename}
            if actual != files.keys():
                return None
            for rel, item in files.items():
                path = target / safe_relative(rel)
                if fingerprint(path) != item["fingerprint"] or item["size"] != item["fingerprint"][0]:
                    return None
            return data
        except (ValueError, KeyError, OSError, TypeError):
            return None

    def check_local_disk_status(self, model_id, force=False):
        st = self.get_sync_state(model_id)
        with self._lock:
            changing = model_id in self._writers
        m = None if changing else self._manifest(model_id, verify=force)
        source = self.source_status(model_id, force)
        total = sum(i["size"] for i in m["files"].values()) / 1024**3 if m else st.get("total_gb", 0)
        return {
            "drive_ready": bool(source.get("disk_ready")),
            "drive_checked": bool(source),
            "local_disk_ready": bool(m),
            "update_available": source.get("update_available"),
            "needs_sync": True,
            "local_dir": str(get_cache_root() / model_id),
            "local_cached_gb": total if m else st.get("copied_gb", 0),
            "total_size_gb": total,
            "sync": st,
        }

    def resolve_local_model_dir(self, model_id):
        if not self.check_local_disk_status(model_id, force=True)["local_disk_ready"]:
            raise GatewayError(
                "local_disk_not_ready",
                "请先手动拉取并校验本地 SSD 权重",
                status_code=409,
                details={"model": model_id, "next_action": "disk/sync"},
            )
        return _child(get_cache_root(), model_id)

    def start_sync(self, model_id):
        spec = settings.model_specs[model_id]
        root = get_cache_root()
        source = spec.directory.absolute()
        if source.is_relative_to(root) or root.is_relative_to(source):
            raise GatewayError("unsafe_cache_root", "源目录与本地缓存重叠", status_code=409)
        self._claim([model_id])
        op = uuid.uuid4().hex
        event = threading.Event()
        with self._condition:
            self._manifest_cache.pop(model_id, None)
            self._cancel_events[model_id] = event
            self._sync_states[model_id] = {
                **_IDLE_SYNC_STATE,
                "status": "running",
                "op_id": op,
                "phase": "queued",
                "started_at": time.time(),
                "last_activity": time.time(),
                "message": "等待传输资源",
            }
        threading.Thread(target=self._transfer, args=(model_id, op, event, root), daemon=True).start()
        return {"accepted": True, "model": model_id, "sync": self.get_sync_state(model_id)}

    def _transfer(self, mid, op, event, root):
        proc = None
        streams = 0

        def publish_state(**kwargs):
            with self._lock:
                state = self._sync_states[mid]
                if mid in self._reserved and "written_bytes" in kwargs:
                    delta = max(0, kwargs["written_bytes"] - state.get("written_bytes", 0))
                    self._reserved[mid] = max(0, self._reserved[mid] - delta)
                state.update(kwargs, last_activity=time.time(), seq=state.get("seq", 0) + 1)

        try:
            root.mkdir(parents=True, exist_ok=True)
            target = _child(root, mid)
            backup = _child(root, ".gateway-old-" + mid)
            if backup.exists() and not target.exists():
                os.replace(backup, target)
            stage = _child(root, ".gateway-transfer-" + mid)
            stage.mkdir(exist_ok=True)
            list(walk_files(stage))
            atomic_json(stage / "operation.json", {"op_id": op})
            if target.exists():
                list(walk_files(target))
            spec = settings.model_specs[mid]
            source = spec.directory.absolute()
            if root.is_relative_to(source) or source.is_relative_to(root):
                raise ValueError("源目录与本地缓存重叠")
            cfg = dict(
                model=mid,
                op_id=op,
                source=str(source),
                local=str(target),
                stage=str(stage),
                required=spec.required_files,
                selected=spec.required_files if mid in ("minimax_h3", "bs_roformer") else None,
                streams=4,
            )
            publish_state(phase="scanning", message="核对源文件与可恢复分块")
            proc = subprocess.Popen(
                owned_command([sys.executable, "-u", "-m", "app.workers.disk_transfer"]),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf8",
                cwd=settings.app_root,
                start_new_session=os.name == "posix",
            )
            inbox = queue.Queue()

            def reader():
                try:
                    for line in proc.stdout:
                        inbox.put(json.loads(line))
                finally:
                    inbox.put(None)

            threading.Thread(target=reader, daemon=True).start()
            proc.stdin.write(json.dumps(cfg) + "\n")
            proc.stdin.flush()
            last = time.monotonic()
            last_saved = 0
            while True:
                if event.is_set():
                    raise InterruptedError()
                if time.monotonic() - last > int(os.getenv("AI_STUDIO_TRANSFER_IDLE_TIMEOUT", "900")):
                    raise TimeoutError("传输进程长时间无进展，已保留断点")
                try:
                    info = inbox.get(timeout=0.2)
                except queue.Empty:
                    continue
                last = time.monotonic()
                if info is None:
                    break
                if "error" in info:
                    raise IOError(info["error"])
                if "streams" in info:
                    with self._condition:
                        self._waiting.append(op)
                        self._condition.wait_for(
                            lambda: (
                                event.is_set()
                                or (self._waiting and self._waiting[0] == op and self._streams > 0)
                            )
                        )
                        if event.is_set():
                            raise InterruptedError()
                        streams = min(info["streams"], self._streams)
                        self._streams -= streams
                        self._waiting.popleft()
                        self._condition.notify_all()
                    proc.stdin.write(str(streams) + chr(10))
                    proc.stdin.flush()
                elif "release_streams" in info:
                    with self._condition:
                        self._streams += streams
                        streams = 0
                        self._condition.notify_all()
                elif "reserve" in info:
                    with self._lock:
                        free = shutil.disk_usage(root).free - sum(self._reserved.values())
                        if info["reserve"] and free < info["reserve"] + _MIN_FREE_RESERVE_BYTES:
                            hint = "；旧版断点可通过手动清理缓存回收" if (stage / "payload").is_dir() else ""
                            raise IOError("SSD 空间不足，已保留断点" + hint)
                        self._reserved[mid] = info["reserve"]
                    proc.stdin.write("ok\n")
                    proc.stdin.flush()
                else:
                    publish_state(**info)
                    if info.get("committed_bytes") and time.monotonic() - last_saved >= 2:
                        atomic_json(stage / "progress.json", self.get_sync_state(mid))
                        last_saved = time.monotonic()
            if proc.wait(timeout=10) != 0:
                raise IOError("传输进程异常退出")
            with self._lock:
                if event.is_set():
                    raise InterruptedError()
                self._sync_states[mid].update(phase="publishing", message="正在提交完整快照")
            os.replace(stage / MANIFEST, target / MANIFEST)
            sync_dir(target)
            _remove(root, backup.name)
            _remove(root, stage.name)
            publish_state(
                status="succeeded",
                phase="complete",
                progress_pct=100,
                eta_sec=0,
                speed_mb_s=0,
                message="本地 SSD 已验证",
            )
            with self._lock:
                self._manifest_cache.pop(mid, None)
                self._sources[mid] = {"disk_ready": True, "missing_files": []}
        except InterruptedError:
            publish_state(phase="stopping", message="等待传输进程停止", speed_mb_s=0, eta_sec=None)
        except Exception as exc:
            publish_state(phase="stopping", error=str(exc), message="传输失败，等待进程退出")
        finally:
            if proc is not None:
                if proc.poll() is None:
                    if os.name == "posix":
                        with contextlib.suppress(ProcessLookupError):
                            os.killpg(proc.pid, signal.SIGTERM)
                    else:
                        with contextlib.suppress(ProcessLookupError):
                            proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        if os.name == "posix":
                            with contextlib.suppress(ProcessLookupError):
                                os.killpg(proc.pid, signal.SIGKILL)
                        else:
                            with contextlib.suppress(ProcessLookupError):
                                proc.kill()
                        proc.wait()
                for pipe in (proc.stdin, proc.stdout):
                    with contextlib.suppress(OSError):
                        pipe.close()
            with self._condition:
                state = self._sync_states[mid]
                if state["status"] == "running":
                    state.update(
                        status="cancelled" if event.is_set() else "failed",
                        phase="complete",
                        message="已取消，已校验分块可续传" if event.is_set() else "磁盘拉取失败",
                        speed_mb_s=0,
                        eta_sec=None,
                    )
                self._streams += streams
                if op in self._waiting:
                    self._waiting.remove(op)
                self._cancel_events.pop(mid, None)
                self._reserved.pop(mid, None)
                self._writers.discard(mid)
                self._condition.notify_all()

    def cancel_sync(self, model_id, op_id=None):
        if model_id not in settings.model_specs:
            raise GatewayError("invalid_model", "未知模型", status_code=400)
        with self._condition:
            st = self._sync_states.get(model_id, _IDLE_SYNC_STATE)
            if op_id and st.get("op_id") != op_id:
                raise GatewayError("operation_changed", "拉取代次已变化", status_code=409)
            ev = self._cancel_events.get(model_id)
            accepted = ev is not None and st["status"] == "running" and st.get("phase") != "publishing"
            if accepted:
                ev.set()
                st["message"] = "正在取消拉取..."
                self._condition.notify_all()
            return {"model": model_id, "cancelled": accepted, "sync": dict(st)}

    def clear_local_cache(self, model_id=None, op_id=None):
        targets = [model_id] if model_id else sorted(settings.model_specs)
        self._claim(targets)
        try:
            root = get_cache_root()
            if op_id and self.get_sync_state(model_id).get("op_id") != op_id:
                raise GatewayError("operation_changed", "缓存代次已变化", status_code=409)
            freed = 0
            cleared = []
            for mid in targets:
                source = settings.model_specs[mid].directory.absolute()
                if root.is_relative_to(source) or source.is_relative_to(root):
                    raise ValueError("缓存与源目录重叠")
                try:
                    for name in (mid, ".gateway-transfer-" + mid, ".gateway-old-" + mid):
                        freed += _remove(root, name)
                except (OSError, ValueError, GatewayError) as exc:
                    raise GatewayError(
                        "disk_clear_failed",
                        str(exc),
                        status_code=409,
                        details={"model": mid, "cleared_models": cleared, "freed_bytes": freed},
                    ) from exc
                cleared.append(mid)
                with self._lock:
                    self._sync_states.pop(mid, None)
                    self._manifest_cache.pop(mid, None)
            return {"cleared_models": targets, "freed_gb": round(freed / 1024**3, 3)}
        finally:
            self._release(targets)


disk_sync_manager = ModelDiskSyncManager()
