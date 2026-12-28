"""Linux-side process supervision shared by both Colab clients."""

import contextlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
import uuid

import requests

STATE = Path("/content/.ai-studio-runtime")
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.local_access import child_environment, private_key, read_private_key, validate_api_key


def identity(pid):
    try:
        fields = (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] == "Z":
            return None
        return (int(fields[2]), int(fields[19]))
    except (OSError, ValueError, IndexError):
        return None


def owned(pid, boot):
    try:
        tag = ("AI_STUDIO_BOOT_ID=" + boot).encode()
        return tag in (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return False


def members(boot):
    return {
        int(p.name): ident
        for p in Path("/proc").iterdir()
        if p.name.isdecimal() and (ident := identity(int(p.name))) and owned(p.name, boot)
    }


def stop(record):
    boot = record.get("boot")
    if not boot:
        return
    for sig, seconds in ((signal.SIGTERM, 12), (signal.SIGKILL, 5)):
        targets = members(boot)
        if not targets:
            return
        for pid, (pgid, ticks) in targets.items():
            if pid == os.getpid() or pgid == os.getpgrp():
                raise RuntimeError("进程归属与运维调用者冲突")
            # Verify on a pidfd to avoid signalling a recycled PID. Children inherit the boot tag.
            try:
                fd = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            try:
                if identity(pid) == (pgid, ticks) and owned(pid, boot):
                    with contextlib.suppress(ProcessLookupError):
                        signal.pidfd_send_signal(fd, sig)
            finally:
                os.close(fd)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not members(boot):
                return
            time.sleep(0.2)
    if members(boot):
        raise RuntimeError("旧服务树仍有存活成员")


def save(record):
    tmp = STATE / "processes.tmp"
    with tmp.open("w") as stream:
        json.dump(record, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, STATE / "processes.json")


def spawn(role, args, log, record, env):
    with open(log, "wb") as output:
        proc = subprocess.Popen(
            args,
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    ident = identity(proc.pid)
    if not ident or ident[0] != proc.pid:
        raise RuntimeError(f"{role} 提前退出")
    record[role] = dict(pid=proc.pid, pgid=ident[0], start_ticks=ident[1])
    save(record)
    return proc


def owns_listener(pid, port):
    inodes = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        if not Path(table).exists():
            continue
        for line in Path(table).read_text().splitlines()[1:]:
            row = line.split()
            if row[3] == "0A" and int(row[1].split(":")[1], 16) == port:
                inodes.add("socket:[" + row[9] + "]")
    for fd in (Path("/proc") / str(pid) / "fd").iterdir():
        with contextlib.suppress(OSError):
            if os.readlink(fd) in inodes:
                return True
    return False


def wait_ready(proc, record, base, seconds):
    deadline = time.monotonic() + seconds
    last = "尚无响应"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"进程提前退出 {proc.returncode}")
        try:
            r = requests.get(base + "/api/v1/system/health/ping", timeout=(2, 3), allow_redirects=False)
            r.raise_for_status()
            obj = r.json()
            if obj.get("status") == "ok" and obj.get("boot_id") == record["boot"]:
                return
            last = "就绪实例身份不符"
        except (requests.RequestException, ValueError) as exc:
            last = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"就绪检查超时 {last}")


def _load_runtime_db_env():
    extra = {}
    for candidate in (
        Path("/content/drive/MyDrive/AI_Studio/database.env"),
        STATE / "database.env",
        ROOT / ".env",
    ):
        if not candidate.is_file():
            continue
        for raw in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if candidate.name == ".env" or k.strip() in {"DATABASE_URL", "DATABASE_DIRECT_URL"}:
                extra[k.strip()] = v.strip().strip("'\"")
    return extra


def _ensure_frontend_built():
    sys.path.insert(0, str(ROOT / "scripts"))
    from ensure_frontend import ensure_frontend_built

    ensure_frontend_built(ROOT, quiet_if_fresh=False)


def _ensure_db_migrated(env):
    # 仅在显式配置了迁移直连串 DATABASE_DIRECT_URL 时执行 Alembic；
    # 若 Colab 实例仅注入最小权限运行时 DATABASE_URL (gateway_app)，跳过 DDL 迁移防止权限拦截。
    direct_url = (env.get("DATABASE_DIRECT_URL") or "").strip()
    if not direct_url.startswith(("postgresql", "postgres://")):
        return
    if not (ROOT / "alembic.ini").is_file():
        return
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env={**child_environment(), "DATABASE_DIRECT_URL": direct_url},
        check=True,
    )


def _runtime_key(*, provision=False):
    if key := os.getenv("API_KEY"):
        return validate_api_key(key)
    path = STATE / "admin.key"
    if not provision:
        return read_private_key(path)
    first = not path.exists()
    key = private_key(path)
    if first:
        print(f"管理密钥已保存于本实例私有文件 {path}", flush=True)
    return key


def deploy():
    import fcntl

    port = int(os.environ.get("REMOTE_PORT", "8000"))
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE / "deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        key = _runtime_key(provision=True)
        previous = STATE / "processes.json"
        if previous.exists():
            stop(json.loads(previous.read_text()))
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError(f"端口 {port} 已有外来监听者，请核对归属") from exc
        _ensure_frontend_built()
        record = dict(
            boot=uuid.uuid4().hex,
            port=port,
            commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        )
        db_defaults = _load_runtime_db_env()
        env = {
            **db_defaults,
            **os.environ,
            "API_KEY": key,
            "AI_STUDIO_BOOT_ID": record["boot"],
            "AI_STUDIO_COMMIT": record["commit"],
            "AI_STUDIO_PUBLIC_ORIGIN_FILE": str(previous),
        }
        _ensure_db_migrated(env)
        # Suppress any migration credential in .env as well as the parent environment.
        env["DATABASE_DIRECT_URL"] = ""
        save(record)
        base = f"http://127.0.0.1:{port}"
        try:
            gateway = spawn(
                "gateway",
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--no-access-log",
                ],
                "/content/api_server.log",
                record,
                env,
            )
            wait_ready(gateway, record, base, 90)
            if not owns_listener(gateway.pid, port):
                raise RuntimeError("监听端口归属未确认")
            log = Path("/content/cloudflared.log")
            tunnel = spawn(
                "tunnel",
                ["/content/cloudflared", "tunnel", "--no-autoupdate", "--url", base],
                log,
                record,
                child_environment(),
            )
            end = time.monotonic() + 60
            while time.monotonic() < end:
                if tunnel.poll() is not None:
                    raise RuntimeError("隧道进程提前退出")
                found = re.search(
                    r"https://[a-z0-9-]+\.trycloudflare\.com\b", log.read_text(errors="replace")
                )
                if found:
                    break
                time.sleep(0.5)
            else:
                raise TimeoutError("新隧道未获得 URL")
            url = found.group()
            wait_ready(tunnel, record, url, 75)
            record["public_origin"] = url
            save(record)
            with contextlib.suppress(requests.RequestException):
                requests.get(
                    base + "/api/v1/system/ready",
                    headers={"X-API-Key": key},
                    timeout=(2, 5),
                    allow_redirects=False,
                )
            print(f"控制台 {url}/  ·  boot {record['boot']}  ·  {record['commit'][:12]}", flush=True)
        except BaseException:
            stop(record)
            raise


def health():
    base = "http://127.0.0.1:" + str(int(os.environ.get("REMOTE_PORT", "8000")))
    key = _runtime_key()
    headers = {"X-API-Key": key}
    for path in ("health", "models"):
        r = requests.get(base + "/api/v1/system/" + path, headers=headers, timeout=15, allow_redirects=False)
        r.raise_for_status()
        data = r.json()
        if path == "health":
            print(json.dumps(data, ensure_ascii=False))
        else:
            for m in data["models"]:
                drive = m["drive_ready"] if m["drive_checked"] else "未探测"
                print(f"{m['id']}  Drive={drive}  SSD={m['local_disk_ready']}  {m['device_detail']}")


if __name__ == "__main__":
    {"deploy": deploy, "health": health}[sys.argv[1]]()
