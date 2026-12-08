#!/usr/bin/env bash
# 本地静默后台启停脚本（脱离当前终端会话运行，不占用对话后台任务）
# 用法：./scripts/local_gateway.sh {start|stop|restart|status|logs}

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8765}"
PID_FILE="${PID_FILE:-/tmp/ai_studio_gateway_${PORT}.pid}"
LOG_FILE="${LOG_FILE:-/tmp/ai_studio_gateway_${PORT}.log}"

find_python() {
  local cand=""
  for cand in \
    "${PYTHON_BIN:-}" \
    "${REPO_ROOT}/.venv/bin/python" \
    "${REPO_ROOT}/.venv/Scripts/python.exe" \
    "/tmp/gateway_preview_venv/bin/python" \
    "$(command -v python3 2>/dev/null || true)" \
    "$(command -v python 2>/dev/null || true)"; do
    if [[ -n "${cand}" && -x "${cand}" ]]; then
      if "${cand}" -c "import uvicorn, fastapi" >/dev/null 2>&1; then
        echo "${cand}"
        return 0
      fi
    fi
  done
  return 1
}

read_pid() {
  if [[ -f "${PID_FILE}" ]]; then
    tr -d '[:space:]' < "${PID_FILE}" 2>/dev/null || true
  fi
}

is_pid_running() {
  local pid="${1:-}"
  [[ -n "${pid}" ]] && kill -0 "${pid}" >/dev/null 2>&1
}

find_port_pids() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -tiTCP:"${PORT}" -sTCP:LISTEN 2>/dev/null || true
  fi
}

cmd_start() {
  local pid
  pid="$(read_pid)"
  if is_pid_running "${pid}"; then
    echo "AI Studio Gateway 已在后台运行 (PID=${pid}) -> http://${HOST}:${PORT}/"
    return 0
  fi
  rm -f "${PID_FILE}"

  local py_bin
  if ! py_bin="$(find_python)"; then
    echo "错误：未找到已安装 fastapi/uvicorn 的 Python 环境，请先安装依赖或指定 PYTHON_BIN。" >&2
    return 1
  fi

  if [[ ! -f "${REPO_ROOT}/frontend/dist/index.html" ]] && command -v npm >/dev/null 2>&1; then
    echo "检测到 frontend/dist 尚未构建，正在构建 Vue 3 前端产物..."
    if [[ ! -d "${REPO_ROOT}/frontend/node_modules" ]]; then
      PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm --prefix "${REPO_ROOT}/frontend" install --no-audit --no-fund
    fi
    npm --prefix "${REPO_ROOT}/frontend" run build
  fi

  mkdir -p "$(dirname "${LOG_FILE}")"
  # 脱离父进程会话与标准流静默启动，兼容 macOS/Linux 与 Windows Git Bash
  pid="$("${py_bin}" - "${py_bin}" "${REPO_ROOT}" "${HOST}" "${PORT}" "${LOG_FILE}" <<'PY'
import os
import subprocess
import sys

py_bin, repo_root, host, port, log_file = sys.argv[1:6]
sys.path.insert(0, repo_root)
from app.core.local_access import configure_local_key
configure_local_key(host)
with open(log_file, "ab") as lf:
    kwargs = dict(
        cwd=repo_root,
        stdin=subprocess.DEVNULL,
        stdout=lf,
        stderr=subprocess.STDOUT,
        env=os.environ.copy(),
    )
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        kwargs["start_new_session"] = True
        kwargs["close_fds"] = True
    proc = subprocess.Popen(
        [py_bin, "-m", "uvicorn", "app.main:app", "--host", host, "--port", port, "--no-access-log"],
        **kwargs,
    )
print(proc.pid)
PY
)"
  echo "${pid}" > "${PID_FILE}"

  # 等待最多 8 秒确认服务监听就绪
  local ok=0
  local i
  for i in $(seq 1 40); do
    if ! is_pid_running "${pid}"; then
      break
    fi
    if "${py_bin}" - "${HOST}" "${PORT}" <<'PY' >/dev/null 2>&1
import socket, sys
s = socket.socket()
s.settimeout(0.3)
try:
    s.connect((sys.argv[1], int(sys.argv[2])))
    sys.exit(0)
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
    then
      ok=1
      break
    fi
    sleep 0.2
  done

  if [[ "${ok}" -eq 1 ]]; then
    echo "AI Studio Gateway 已静默后台启动 (PID=${pid}) -> http://${HOST}:${PORT}/"
    echo "日志文件：${LOG_FILE}"
    return 0
  fi

  echo "错误：服务启动失败，最近日志如下：" >&2
  tail -n 20 "${LOG_FILE}" >&2 || true
  rm -f "${PID_FILE}"
  return 1
}

cmd_stop() {
  local stopped=0
  local pid
  pid="$(read_pid)"

  if is_pid_running "${pid}"; then
    kill "${pid}" >/dev/null 2>&1 || true
    local i
    for i in $(seq 1 25); do
      if ! is_pid_running "${pid}"; then
        break
      fi
      sleep 0.2
    done
    if is_pid_running "${pid}"; then
      kill -9 "${pid}" >/dev/null 2>&1 || true
    fi
    stopped=1
  fi
  rm -f "${PID_FILE}"

  # 兜底清理同端口残留监听进程
  local extra_pid
  for extra_pid in $(find_port_pids); do
    if is_pid_running "${extra_pid}"; then
      kill "${extra_pid}" >/dev/null 2>&1 || true
      sleep 0.3
      if is_pid_running "${extra_pid}"; then
        kill -9 "${extra_pid}" >/dev/null 2>&1 || true
      fi
      stopped=1
    fi
  done

  if [[ "${stopped}" -eq 1 ]]; then
    echo "AI Studio Gateway 已停止 (端口 ${PORT})"
  else
    echo "AI Studio Gateway 当前未运行 (端口 ${PORT})"
  fi
}

cmd_status() {
  local pid
  pid="$(read_pid)"
  if is_pid_running "${pid}"; then
    echo "状态：运行中 (PID=${pid})"
    echo "地址：http://${HOST}:${PORT}/"
    echo "日志：${LOG_FILE}"
    return 0
  fi
  local listen_pids
  listen_pids="$(find_port_pids | tr '\n' ' ' | sed 's/ *$//')"
  if [[ -n "${listen_pids}" ]]; then
    echo "状态：端口 ${PORT} 正被进程占用 (PID=${listen_pids}，未由 PID 文件托管)"
    return 0
  fi
  echo "状态：已停止 (端口 ${PORT})"
  return 0
}

cmd_logs() {
  local lines="${1:-50}"
  if [[ ! -f "${LOG_FILE}" ]]; then
    echo "日志文件尚不存在：${LOG_FILE}"
    return 0
  fi
  tail -n "${lines}" "${LOG_FILE}"
}

case "${1:-status}" in
  start)   cmd_start ;;
  stop)    cmd_stop ;;
  restart) cmd_stop; cmd_start ;;
  status)  cmd_status ;;
  logs)    cmd_logs "${2:-50}" ;;
  *)
    echo "用法：$0 {start|stop|restart|status|logs [行数]}" >&2
    exit 1
    ;;
esac
