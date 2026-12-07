#!/usr/bin/env bash
# Google Colab CLI 远程运维脚本（免网页部署、热更新、查日志与端口转发）
# 依赖：uv tool install google-colab-cli
# 用法：./scripts/colab_remote.sh <command> [args...]

set -euo pipefail

is_windows() {
  case "$(uname -s 2>/dev/null || true)" in
    MINGW*|MSYS*|CYGWIN*) return 0 ;;
    *) return 1 ;;
  esac
}

if is_windows; then
  # 防止 Windows Git Bash (MSYS2) 自动将 /content/... 等远端 Linux 路径改写为本地 Windows 路径
  export MSYS_NO_PATHCONV=1
  export MSYS2_ARG_CONV_EXCL="*"
  export PYTHONUTF8=1
  export PYTHONIOENCODING=utf-8
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

COLAB_SESSION="${COLAB_SESSION:-gateway}"
COLAB_GPU="${COLAB_GPU:-L4}"
API_KEY="${API_KEY:-sk-studio-8888}"
REMOTE_DIR="${REMOTE_DIR:-/content/gateway}"
REMOTE_PORT="${REMOTE_PORT:-8000}"

if [[ -n "${REPO_URL:-}" ]]; then
  EFFECTIVE_REPO_URL="${REPO_URL}"
else
  EFFECTIVE_REPO_URL="$(git -C "${REPO_ROOT}" remote get-url origin 2>/dev/null || echo "https://github.com/huolongguo-no-chili/Ai_Studio_Gateway.git")"
fi

find_colab() {
  local cand=""
  local uv_bin_dir=""
  if command -v uv >/dev/null 2>&1; then
    uv_bin_dir="$(uv tool dir --bin 2>/dev/null || true)"
  fi
  for cand in \
    "${COLAB_BIN:-}" \
    "$(command -v colab 2>/dev/null || true)" \
    "${HOME}/.local/bin/colab" \
    "${HOME}/.local/bin/colab.exe" \
    "${UV_TOOL_BIN_DIR:-}/colab" \
    "${UV_TOOL_BIN_DIR:-}/colab.exe" \
    "${uv_bin_dir}/colab" \
    "${uv_bin_dir}/colab.exe" \
    "${HOME}/scoop/persist/uv/tools/shims/colab.exe" \
    "${HOME}/scoop/shims/colab.exe"; do
    if [[ -n "${cand}" && -x "${cand}" ]]; then
      echo "${cand}"
      return 0
    fi
  done
  echo "错误：未找到 colab CLI，请先执行：uv tool install google-colab-cli" >&2
  return 1
}

find_colab_python() {
  local cand=""
  local uv_tool_dir=""
  if command -v uv >/dev/null 2>&1; then
    uv_tool_dir="$(uv tool dir 2>/dev/null || true)"
  fi
  local real_dir=""
  real_dir="$(dirname "$(realpath "${COLAB}" 2>/dev/null || echo "${COLAB}")")"
  for cand in \
    "${real_dir}/python" \
    "${real_dir}/python.exe" \
    "${uv_tool_dir}/google-colab-cli/bin/python" \
    "${uv_tool_dir}/google-colab-cli/Scripts/python.exe" \
    "${UV_TOOL_DIR:-}/google-colab-cli/bin/python" \
    "${UV_TOOL_DIR:-}/google-colab-cli/Scripts/python.exe" \
    "${HOME}/.local/share/uv/tools/google-colab-cli/bin/python" \
    "${HOME}/scoop/persist/uv/tools/versions/google-colab-cli/Scripts/python.exe" \
    "${APPDATA:-}/uv/tools/google-colab-cli/Scripts/python.exe" \
    "${LOCALAPPDATA:-}/uv/tools/google-colab-cli/Scripts/python.exe"; do
    if [[ -n "${cand}" && -x "${cand}" ]]; then
      echo "${cand}"
      return 0
    fi
  done
  return 1
}

COLAB="$(find_colab)"

print_help() {
  cat <<EOF
AI Studio Gateway — Google Colab CLI 远程运维脚本

当前默认参数（可通过环境变量覆盖）：
  COLAB_SESSION = ${COLAB_SESSION}
  COLAB_GPU     = ${COLAB_GPU}
  API_KEY       = (已配置，默认 sk-studio-8888)
  REPO_URL      = ${EFFECTIVE_REPO_URL}

常用子命令：
  whoami                  查看当前已授权 Google 账号与 OAuth 权限
  usage                   查看 Colab Pro+ 剩余计算单元与消耗速率
  sessions                列出云端全部活跃 Colab 会话
  status [会话名]          查看指定会话的显卡与运行状态
  url [会话名]             打印可附着同一 VM 的 Colab 网页链接（不另开新卡）
  new [GPU型号]           持续重试申请指定 GPU 会话直到分配成功（默认 L4；遇 503/超时自动轮询重试，每轮前防重检查）
  attach [会话名] [端点]   接管已在云端运行的 Colab GPU 实例并绑定为本地会话
  drivemount [挂载路径]    交互式挂载 Google Drive 到 /content/drive（需本人终端运行）
  setup                   拉取仓库并执行 scripts/setup_colab.sh 初始化全部环境
  deploy                  拉取最新代码并重启网关与 Cloudflare 公网隧道，输出访问链接
  restart                 不拉取代码，仅重启网关与 Cloudflare 公网隧道
  health                  查询远端网关健康度、显存/内存占用与 6 模型物理状态
  logs [行数]              查看远端 GPU 显存、网关日志、ComfyUI 日志与隧道日志（默认 35 行）
  tunnel [本地端口]        通过 SSH ProxyCommand 将远端 ${REMOTE_PORT} 端口映射到本地（默认 8000）
  stop [会话名]            停止并释放远程 GPU 会话（停止计费）
EOF
}

cmd_new() {
  local gpu="${1:-${COLAB_GPU}}"
  local max_attempts="${COLAB_NEW_MAX_ATTEMPTS:-0}"     # 0 表示持续重试直到申请成功
  local retry_interval="${COLAB_NEW_RETRY_INTERVAL:-8}" # 每次失败后的重试间隔（秒）
  local attempt=0

  while true; do
    attempt=$((attempt + 1))

    # 每轮申请前先做防重检查：若服务端已有在线实例（如上一轮超时但实际已建成功，或网页端已连上），直接接管避免多开计费
    if cmd_attach "${COLAB_SESSION}" "" >/dev/null 2>&1; then
      echo "[$(date +%H:%M:%S)] 检测到云端已有活跃运行时，已自动接管并绑定为会话 '${COLAB_SESSION}'（防止重复开卡）。"
      "${COLAB}" status -s "${COLAB_SESSION}" || true
      return 0
    fi

    if [[ "${max_attempts}" -gt 0 ]]; then
      echo "[$(date +%H:%M:%S)] 第 ${attempt}/${max_attempts} 次申请 ${gpu}（会话 ${COLAB_SESSION}）..."
    else
      echo "[$(date +%H:%M:%S)] 第 ${attempt} 次申请 ${gpu}（会话 ${COLAB_SESSION}，持续重试模式）..."
    fi

    local out=""
    local rc=0
    set +e
    out="$(COLAB_CLI_ASSIGN_RETRIES=0 "${COLAB}" new -s "${COLAB_SESSION}" --gpu "${gpu}" 2>&1)"
    rc=$?
    set -e

    if [[ "${rc}" -eq 0 ]]; then
      echo "${out}"
      echo "[$(date +%H:%M:%S)] [OK] 第 ${attempt} 次申请成功，${gpu} 运行时已就绪！"
      return 0
    fi

    echo "${out}" >&2

    # 识别明确不可重试的硬错误（鉴权失败、配额上限、账号无该卡权限）立即中止，避免无效空转
    if echo "${out}" | grep -qiE "401|403|unauthorized|TooManyAssignments|412|rejected accelerator|no quota or entitlement"; then
      echo "[$(date +%H:%M:%S)] [中止] 检测到鉴权/配额/权限类硬错误，停止重试，请先处理原因。" >&2
      return "${rc}"
    fi

    if [[ "${max_attempts}" -gt 0 && "${attempt}" -ge "${max_attempts}" ]]; then
      echo "[$(date +%H:%M:%S)] [结束] 已达到最大重试次数 (${max_attempts})，仍未分配到 ${gpu}。" >&2
      return "${rc}"
    fi

    echo "[$(date +%H:%M:%S)] 本轮未分配成功（503/超时/机房繁忙），${retry_interval}s 后自动发起下一轮申请..."
    sleep "${retry_interval}"
  done
}

cmd_attach() {
  local target_session="${1:-${COLAB_SESSION}}"
  local target_endpoint="${2:-}"
  local colab_py=""
  if ! colab_py="$(find_colab_python)"; then
    echo "错误：未找到 google-colab-cli 内部 Python 环境，请确认已通过 uv tool install google-colab-cli 安装。" >&2
    return 1
  fi

  "${colab_py}" - "${target_session}" "${target_endpoint}" <<'PY'
import sys
from colab_cli.common import state
from colab_cli.state import SessionState

session_name = sys.argv[1]
want_ep = sys.argv[2].strip() if len(sys.argv) > 2 else ""

assignments = state.client.list_assignments()
if not assignments:
    print("[colab] 云端当前没有运行中的 Colab 实例。请先在 https://colab.research.google.com/ 连接 GPU 后再执行 attach。", file=sys.stderr)
    raise SystemExit(1)

chosen = None
if want_ep:
    for a in assignments:
        if a.endpoint == want_ep:
            chosen = a
            break
    if chosen is None:
        print(f"[colab] 未找到 endpoint={want_ep} 的在线实例。当前在线：{[a.endpoint for a in assignments]}", file=sys.stderr)
        raise SystemExit(1)
elif len(assignments) == 1:
    chosen = assignments[0]
else:
    print("[colab] 检测到多个在线 Colab 实例，请指定 endpoint 作为第二个参数：", file=sys.stderr)
    for a in assignments:
        print(f"  - endpoint={a.endpoint}  accelerator={a.accelerator}  variant={a.variant}", file=sys.stderr)
    raise SystemExit(1)

def _enum_str(val, default=""):
    if val is None:
        return default
    return str(getattr(val, "value", val))

info = chosen.runtime_proxy_info
raw_shape = getattr(chosen, "machine_shape", getattr(chosen, "shape", "STANDARD"))
sess = SessionState(
    name=session_name,
    token=info.token,
    url=info.url,
    endpoint=chosen.endpoint,
    token_expires_at=info.expires_at(),
    variant=_enum_str(chosen.variant, "DEFAULT"),
    accelerator=_enum_str(chosen.accelerator, "NONE"),
    machine_shape=_enum_str(raw_shape, "STANDARD"),
)
state.store.add(sess)
print(f"[OK] 已接管云端运行时并绑定为会话 '{session_name}'")
print(f"     Endpoint   : {chosen.endpoint}")
print(f"     Accelerator: {chosen.accelerator} ({chosen.variant})")
PY
}

cmd_setup() {
  "${COLAB}" exec -s "${COLAB_SESSION}" --timeout 0 \
    --env "REPO_URL=${EFFECTIVE_REPO_URL}" \
    --env "REMOTE_DIR=${REMOTE_DIR}" <<'PY'
import os
import subprocess
from pathlib import Path

repo_url = os.environ["REPO_URL"]
remote_dir = Path(os.environ["REMOTE_DIR"])

def run(cmd, cwd=None):
    print(f"\n>>> {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)

if (remote_dir / ".git").exists():
    run(["git", "fetch", "origin"], cwd=str(remote_dir))
    run(["git", "reset", "--hard", "origin/main"], cwd=str(remote_dir))
else:
    run(["rm", "-rf", str(remote_dir)])
    run(["git", "clone", repo_url, str(remote_dir)])

run(["bash", str(remote_dir / "scripts" / "setup_colab.sh")])
print("\n[OK] Colab 环境与仓库初始化完成。", flush=True)
PY
}

cmd_deploy() {
  local do_pull="${1:-1}"
  "${COLAB}" exec -s "${COLAB_SESSION}" --timeout 0 \
    --env "REPO_URL=${EFFECTIVE_REPO_URL}" \
    --env "REMOTE_DIR=${REMOTE_DIR}" \
    --env "REMOTE_PORT=${REMOTE_PORT}" \
    --env "API_KEY=${API_KEY}" \
    --env "DO_PULL=${do_pull}" <<'PY'
import os
import re
import subprocess
import sys
import time
from pathlib import Path
import requests

repo_url = os.environ["REPO_URL"]
remote_dir = Path(os.environ["REMOTE_DIR"])
port = os.environ["REMOTE_PORT"]
api_key = os.environ["API_KEY"]
do_pull = os.environ.get("DO_PULL", "1") == "1"

drive_models = Path("/content/drive/MyDrive/AI_Studio/models")
if not drive_models.exists():
    print("[警告] 未检测到 /content/drive/MyDrive/AI_Studio/models，如尚未挂载云盘请在本地终端运行：", flush=True)
    print("       ./scripts/colab_remote.sh drivemount", flush=True)

if do_pull:
    if (remote_dir / ".git").exists():
        subprocess.run(["git", "fetch", "origin"], cwd=str(remote_dir), check=True)
        subprocess.run(["git", "reset", "--hard", "origin/main"], cwd=str(remote_dir), check=True)
    else:
        subprocess.run(["rm", "-rf", str(remote_dir)], check=True)
        subprocess.run(["git", "clone", repo_url, str(remote_dir)], check=True)
    head = subprocess.check_output(["git", "log", "-1", "--oneline"], cwd=str(remote_dir), text=True).strip()
    print(f"[代码版本] {head}", flush=True)

# 停止旧网关、旧隧道及可能遗留的隔离守护/ComfyUI 孤儿进程（SIGTERM 优雅停止，超时自动补 SIGKILL 彻底防幽灵显存）
def _stop_patterns(patterns, grace_sec=2.5):
    for pat in patterns:
        subprocess.run(["pkill", "-TERM", "-f", pat], check=False)
    deadline = time.monotonic() + grace_sec
    while time.monotonic() < deadline:
        alive = [
            pat for pat in patterns
            if subprocess.run(["pgrep", "-f", pat], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        ]
        if not alive:
            return
        time.sleep(0.25)
    for pat in patterns:
        if subprocess.run(["pgrep", "-f", pat], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            print(f"[清理] 进程未在 {grace_sec}s 内退出，执行 SIGKILL 强杀：{pat}", flush=True)
            subprocess.run(["pkill", "-KILL", "-f", pat], check=False)
    time.sleep(0.8)

_stop_patterns([
    "uvicorn app.main:app",
    "/content/cloudflared",
    "app/workers/asr_daemon.py",
    "main.py --listen 127.0.0.1 --port 8188",
])

# 脱离当前内核会话静默拉起 uvicorn（使用当前 sys.executable 确保依赖一致，exec 退出后持续常驻）
env = os.environ.copy()
env["API_KEY"] = api_key
api_log_path = Path("/content/api_server.log")
with open(api_log_path, "wb") as api_log:
    api_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(remote_dir),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=api_log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )

healthy = False
for _ in range(30):
    try:
        r = requests.get(f"http://127.0.0.1:{port}/api/v1/system/health", timeout=1.5)
        if r.status_code == 200:
            healthy = True
            break
    except Exception:
        pass
    time.sleep(1)

if not healthy:
    print("[错误] 网关启动未通过健康检查，最近日志：", flush=True)
    print(api_log_path.read_text(encoding="utf-8", errors="ignore")[-2000:], flush=True)
    raise SystemExit(1)

print(f"[OK] Uvicorn 网关已就绪 (PID={api_proc.pid}, port={port})", flush=True)

cf_bin = Path("/content/cloudflared")
cf_log_path = Path("/content/cloudflared.log")
pub_url = None
if cf_bin.exists() and cf_bin.stat().st_size > 0:
    with open(cf_log_path, "wb") as cf_log:
        subprocess.Popen(
            [str(cf_bin), "tunnel", "--url", f"http://127.0.0.1:{port}"],
            stdin=subprocess.DEVNULL,
            stdout=cf_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    for _ in range(30):
        time.sleep(1)
        if cf_log_path.exists():
            m = re.search(
                r"https://[a-zA-Z0-9-]+\.trycloudflare\.com",
                cf_log_path.read_text(encoding="utf-8", errors="ignore"),
            )
            if m:
                pub_url = m.group(0)
                break
else:
    print("[提示] 未检测到 /content/cloudflared，请先运行 ./scripts/colab_remote.sh setup 或使用本地 SSH 隧道", flush=True)

if pub_url:
    print(f"Console : {pub_url}/?key={api_key}", flush=True)
    print(f"API Base: {pub_url}", flush=True)
    print(f"OpenAPI : {pub_url}/docs", flush=True)
else:
    print("[提示] 尚未从 cloudflared 日志解析到公网域名，可用 ./scripts/colab_remote.sh logs 查看详情。", flush=True)
PY
}

cmd_health() {
  "${COLAB}" exec -s "${COLAB_SESSION}" --timeout 30 \
    --env "REMOTE_PORT=${REMOTE_PORT}" <<'PY'
import json
import os
import requests

port = os.environ["REMOTE_PORT"]
h = requests.get(f"http://127.0.0.1:{port}/api/v1/system/health?refresh=true", timeout=5).json()
m = requests.get(f"http://127.0.0.1:{port}/api/v1/system/models", timeout=10).json()
print("=== Health ===")
print(json.dumps(h, ensure_ascii=False, indent=2))
print("\n=== Models ===")
for item in m.get("models", []):
    state = "VRAM" if item.get("in_vram") else ("RAM" if item.get("in_ram") else "UNLOADED")
    disk = "READY" if item.get("disk_ready") else "MISSING"
    print(f"- {item['id']:14s} | disk={disk:7s} | state={state:8s} | device={item.get('device_detail')}")
PY
}

cmd_logs() {
  local lines="${1:-35}"
  "${COLAB}" exec -s "${COLAB_SESSION}" --timeout 30 \
    --env "LOG_LINES=${lines}" <<'PY'
import os
import re
import subprocess
from pathlib import Path

n = int(os.environ.get("LOG_LINES", "35"))
print("=== GPU 显存实时占用 ===")
proc = subprocess.run(
    ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader"],
    capture_output=True, text=True,
)
print(proc.stdout.strip() or proc.stderr.strip() or "(无 GPU)")

cf = Path("/content/cloudflared.log")
if cf.exists():
    m = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", cf.read_text(encoding="utf-8", errors="ignore"))
    if m:
        print(f"\n=== 当前公网隧道 ===\n{m.group(0)}")

for title, path in (
    ("网关日志", "/content/api_server.log"),
    ("ComfyUI 日志", "/content/comfyui.log"),
    ("隧道日志", "/content/cloudflared.log"),
):
    p = Path(path)
    print(f"\n=== {title} ({path}) ===")
    if p.exists():
        text_lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        print("\n".join(text_lines[-n:]) if text_lines else "(空)")
    else:
        print("(尚未生成)")
PY
}

cmd_tunnel() {
  local local_port="${1:-8000}"
  if [[ ! -f "${HOME}/.ssh/id_ed25519.pub" && ! -f "${HOME}/.ssh/id_ecdsa.pub" ]]; then
    echo "提示：使用 SSH 端口转发需本机具备 SSH 密钥，请先执行一次：" >&2
    echo "  ssh-keygen -t ed25519 -N \"\" -f ~/.ssh/id_ed25519" >&2
    return 1
  fi
  echo "正在建立本地端口转发：http://127.0.0.1:${local_port}/ -> Colab(${COLAB_SESSION}):${REMOTE_PORT}"
  echo "按 Ctrl+C 结束转发。"
  local known_hosts="/dev/null"
  if is_windows; then
    known_hosts="NUL"
  fi
  exec ssh -N \
    -L "127.0.0.1:${local_port}:127.0.0.1:${REMOTE_PORT}" \
    -o "StrictHostKeyChecking=no" \
    -o "UserKnownHostsFile=${known_hosts}" \
    -o "ProxyCommand=\"${COLAB}\" ssh --proxy-mode -s ${COLAB_SESSION}" \
    root@colab
}

case "${1:-help}" in
  version)
    "${COLAB}" version
    ;;
  whoami)
    "${COLAB}" whoami
    ;;
  usage)
    "${COLAB}" usage
    ;;
  sessions)
    "${COLAB}" sessions
    ;;
  status)
    "${COLAB}" status -s "${2:-${COLAB_SESSION}}"
    ;;
  url)
    "${COLAB}" url -s "${2:-${COLAB_SESSION}}"
    ;;
  new)
    cmd_new "${2:-${COLAB_GPU}}"
    ;;
  attach)
    cmd_attach "${2:-${COLAB_SESSION}}" "${3:-}"
    ;;
  drivemount)
    "${COLAB}" drivemount -s "${COLAB_SESSION}" "${2:-/content/drive}"
    ;;
  setup)
    cmd_setup
    ;;
  deploy)
    cmd_deploy 1
    ;;
  restart)
    cmd_deploy 0
    ;;
  health)
    cmd_health
    ;;
  logs)
    cmd_logs "${2:-35}"
    ;;
  tunnel)
    cmd_tunnel "${2:-8000}"
    ;;
  stop)
    "${COLAB}" stop -s "${2:-${COLAB_SESSION}}"
    ;;
  help|-h|--help)
    print_help
    ;;
  *)
    echo "未知子命令: ${1}" >&2
    print_help >&2
    exit 1
    ;;
esac
