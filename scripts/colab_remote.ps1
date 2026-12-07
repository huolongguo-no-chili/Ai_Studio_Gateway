# Google Colab CLI 远程运维脚本（Windows PowerShell 版，与 scripts/colab_remote.sh 能力完全一致）
# 依赖：uv tool install google-colab-cli
# 用法：.\scripts\colab_remote.ps1 <command> [args...]

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Command = "help",
    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]]$RestArgs = @()
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# 统一 UTF-8 编码，避免 PowerShell 5.1 中文乱码
$script:Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
try {
    [Console]::InputEncoding = $script:Utf8NoBom
    [Console]::OutputEncoding = $script:Utf8NoBom
} catch {
}
$OutputEncoding = $script:Utf8NoBom
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

# 自动同步用户级环境变量（刚通过 scoop/uv 安装后无需重启终端即可生效）
foreach ($envKey in @("UV_CACHE_DIR", "UV_PYTHON_BIN_DIR", "UV_PYTHON_INSTALL_DIR", "UV_TOOL_BIN_DIR", "UV_TOOL_DIR")) {
    if (-not (Get-Item "Env:$envKey" -ErrorAction SilentlyContinue)) {
        $userVal = [System.Environment]::GetEnvironmentVariable($envKey, "User")
        if ($userVal) {
            Set-Item "Env:$envKey" $userVal
        }
    }
}
$userPath = [System.Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath) {
    $currentEntries = @($env:Path -split ';' | Where-Object { $_ })
    foreach ($entry in ($userPath -split ';' | Where-Object { $_ })) {
        if ($currentEntries -notcontains $entry) {
            $env:Path = "$entry;$env:Path"
            $currentEntries += $entry
        }
    }
}

$script:ScriptDir = $PSScriptRoot
$script:RepoRoot = Split-Path -Parent $script:ScriptDir

$script:ColabSession = if ($env:COLAB_SESSION) { $env:COLAB_SESSION } else { "gateway" }
$script:ColabGpu = if ($env:COLAB_GPU) { $env:COLAB_GPU } else { "L4" }
$script:ApiKey = if ($env:API_KEY) { $env:API_KEY } else { "sk-studio-8888" }
$script:RemoteDir = if ($env:REMOTE_DIR) { $env:REMOTE_DIR } else { "/content/gateway" }
$script:RemotePort = if ($env:REMOTE_PORT) { $env:REMOTE_PORT } else { "8000" }

if ($env:REPO_URL) {
    $script:EffectiveRepoUrl = $env:REPO_URL
} else {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $gitUrl = (& git -C $script:RepoRoot remote get-url origin 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $gitUrl) {
            $script:EffectiveRepoUrl = $gitUrl
        } else {
            $script:EffectiveRepoUrl = "https://github.com/huolongguo-no-chili/Ai_Studio_Gateway.git"
        }
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Find-Colab {
    $candidates = New-Object System.Collections.Generic.List[string]
    if ($env:COLAB_BIN) { $candidates.Add($env:COLAB_BIN) }

    $cmd = Get-Command colab -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { $candidates.Add($cmd.Source) }

    if ($env:UV_TOOL_BIN_DIR) {
        $candidates.Add((Join-Path $env:UV_TOOL_BIN_DIR "colab.exe"))
        $candidates.Add((Join-Path $env:UV_TOOL_BIN_DIR "colab"))
    }

    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $uvBinDir = (& $uvCmd.Source tool dir --bin 2>$null | Out-String).Trim()
            if ($LASTEXITCODE -eq 0 -and $uvBinDir) {
                $candidates.Add((Join-Path $uvBinDir "colab.exe"))
                $candidates.Add((Join-Path $uvBinDir "colab"))
            }
        } finally {
            $ErrorActionPreference = $prevEap
        }
    }

    if ($env:USERPROFILE) {
        $candidates.Add((Join-Path $env:USERPROFILE ".local\bin\colab.exe"))
        $candidates.Add((Join-Path $env:USERPROFILE "scoop\persist\uv\tools\shims\colab.exe"))
        $candidates.Add((Join-Path $env:USERPROFILE "scoop\shims\colab.exe"))
    }

    foreach ($cand in $candidates) {
        if ($cand -and (Test-Path -LiteralPath $cand -PathType Leaf)) {
            return $cand
        }
    }

    [Console]::Error.WriteLine("错误：未找到 colab CLI，请先执行：uv tool install google-colab-cli")
    exit 1
}

function Find-ColabPython {
    param([string]$ColabExe)

    $candidates = New-Object System.Collections.Generic.List[string]

    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $uvToolDir = (& $uvCmd.Source tool dir 2>$null | Out-String).Trim()
            if ($LASTEXITCODE -eq 0 -and $uvToolDir) {
                $candidates.Add((Join-Path $uvToolDir "google-colab-cli\Scripts\python.exe"))
                $candidates.Add((Join-Path $uvToolDir "google-colab-cli\bin\python"))
            }
        } finally {
            $ErrorActionPreference = $prevEap
        }
    }

    if ($env:UV_TOOL_DIR) {
        $candidates.Add((Join-Path $env:UV_TOOL_DIR "google-colab-cli\Scripts\python.exe"))
        $candidates.Add((Join-Path $env:UV_TOOL_DIR "google-colab-cli\bin\python"))
    }

    if ($ColabExe) {
        $exeDir = Split-Path -Parent $ColabExe
        $candidates.Add((Join-Path $exeDir "python.exe"))
        $candidates.Add((Join-Path $exeDir "python"))
    }

    if ($env:USERPROFILE) {
        $candidates.Add((Join-Path $env:USERPROFILE "scoop\persist\uv\tools\versions\google-colab-cli\Scripts\python.exe"))
        $candidates.Add((Join-Path $env:USERPROFILE ".local\share\uv\tools\google-colab-cli\Scripts\python.exe"))
    }
    if ($env:APPDATA) {
        $candidates.Add((Join-Path $env:APPDATA "uv\tools\google-colab-cli\Scripts\python.exe"))
    }
    if ($env:LOCALAPPDATA) {
        $candidates.Add((Join-Path $env:LOCALAPPDATA "uv\tools\google-colab-cli\Scripts\python.exe"))
    }

    foreach ($cand in $candidates) {
        if ($cand -and (Test-Path -LiteralPath $cand -PathType Leaf)) {
            return $cand
        }
    }
    return $null
}

function Write-TempPy {
    param([string]$Code)
    $tmpPath = Join-Path ([System.IO.Path]::GetTempPath()) ("colab_remote_" + [System.Guid]::NewGuid().ToString("N") + ".py")
    $normalized = $Code -replace "`r`n", "`n"
    [System.IO.File]::WriteAllText($tmpPath, $normalized, $script:Utf8NoBom)
    return $tmpPath
}

function Invoke-ColabExec {
    param(
        [string]$Code,
        [string]$Timeout = "0",
        [string[]]$EnvPairs = @()
    )
    $tmpPy = Write-TempPy -Code $Code
    try {
        $cliArgs = New-Object System.Collections.Generic.List[string]
        $cliArgs.Add("exec")
        $cliArgs.Add("-s")
        $cliArgs.Add($script:ColabSession)
        $cliArgs.Add("--timeout")
        $cliArgs.Add($Timeout)
        foreach ($pair in $EnvPairs) {
            $cliArgs.Add("--env")
            $cliArgs.Add($pair)
        }
        $cliArgs.Add("-f")
        $cliArgs.Add($tmpPy)

        & $script:ColabBin @cliArgs
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    } finally {
        Remove-Item -LiteralPath $tmpPy -Force -ErrorAction SilentlyContinue
    }
}

function Show-Help {
    @"
AI Studio Gateway — Google Colab CLI 远程运维脚本 (Windows PowerShell)

当前默认参数（可通过环境变量覆盖）：
  COLAB_SESSION = $($script:ColabSession)
  COLAB_GPU     = $($script:ColabGpu)
  API_KEY       = (已配置，默认 sk-studio-8888)
  REPO_URL      = $($script:EffectiveRepoUrl)

常用子命令：
  whoami                  查看当前已授权 Google 账号与 OAuth 权限（首次运行自动触发登录）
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
  tunnel [本地端口]        通过 SSH ProxyCommand 将远端 $($script:RemotePort) 端口映射到本地（默认 8000）
  stop [会话名]            停止并释放远程 GPU 会话（停止计费）
"@
}

function Invoke-Attach {
    param(
        [string]$TargetSession = $script:ColabSession,
        [string]$TargetEndpoint = "",
        [switch]$Silent
    )

    $colabPy = Find-ColabPython -ColabExe $script:ColabBin
    if (-not $colabPy) {
        if (-not $Silent) {
            [Console]::Error.WriteLine("错误：未找到 google-colab-cli 内部 Python 环境，请确认已通过 uv tool install google-colab-cli 安装。")
        }
        return 1
    }

    $pyCode = @'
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
'@

    $tmpPy = Write-TempPy -Code $pyCode
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($Silent) {
            $null = & $colabPy $tmpPy $TargetSession $TargetEndpoint 2>&1
        } else {
            & $colabPy $tmpPy $TargetSession $TargetEndpoint
        }
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
        Remove-Item -LiteralPath $tmpPy -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-New {
    param([string]$Gpu)
    if (-not $Gpu) { $Gpu = $script:ColabGpu }
    $maxAttempts = if ($env:COLAB_NEW_MAX_ATTEMPTS) { [int]$env:COLAB_NEW_MAX_ATTEMPTS } else { 0 }
    $retryInterval = if ($env:COLAB_NEW_RETRY_INTERVAL) { [int]$env:COLAB_NEW_RETRY_INTERVAL } else { 8 }
    $attempt = 0

    while ($true) {
        $attempt++

        # 每轮申请前先做防重检查：若服务端已有在线实例，直接接管避免多开计费
        if ((Invoke-Attach -TargetSession $script:ColabSession -TargetEndpoint "" -Silent) -eq 0) {
            $ts = Get-Date -Format "HH:mm:ss"
            Write-Output "[$ts] 检测到云端已有活跃运行时，已自动接管并绑定为会话 '$($script:ColabSession)'（防止重复开卡）。"
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                & $script:ColabBin status -s $script:ColabSession
            } finally {
                $ErrorActionPreference = $prevEap
            }
            return
        }

        $ts = Get-Date -Format "HH:mm:ss"
        if ($maxAttempts -gt 0) {
            Write-Output "[$ts] 第 ${attempt}/${maxAttempts} 次申请 ${Gpu}（会话 $($script:ColabSession)）..."
        } else {
            Write-Output "[$ts] 第 ${attempt} 次申请 ${Gpu}（会话 $($script:ColabSession)，持续重试模式）..."
        }

        $prevRetries = $env:COLAB_CLI_ASSIGN_RETRIES
        $env:COLAB_CLI_ASSIGN_RETRIES = "0"
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $outText = ""
        $rc = 0
        try {
            $rawOut = & $script:ColabBin new -s $script:ColabSession --gpu $Gpu 2>&1
            $rc = $LASTEXITCODE
            $outText = (($rawOut | ForEach-Object { $_.ToString() }) -join "`n").Trim()
        } finally {
            $ErrorActionPreference = $prevEap
            if ($null -eq $prevRetries) {
                Remove-Item Env:COLAB_CLI_ASSIGN_RETRIES -ErrorAction SilentlyContinue
            } else {
                $env:COLAB_CLI_ASSIGN_RETRIES = $prevRetries
            }
        }

        if ($rc -eq 0) {
            if ($outText) { Write-Output $outText }
            $ts = Get-Date -Format "HH:mm:ss"
            Write-Output "[$ts] [OK] 第 ${attempt} 次申请成功，${Gpu} 运行时已就绪！"
            return
        }

        if ($outText) { [Console]::Error.WriteLine($outText) }

        # 识别明确不可重试的硬错误立即中止，避免无效空转
        if ($outText -match "(?i)401|403|unauthorized|TooManyAssignments|412|rejected accelerator|no quota or entitlement") {
            $ts = Get-Date -Format "HH:mm:ss"
            [Console]::Error.WriteLine("[$ts] [中止] 检测到鉴权/配额/权限类硬错误，停止重试，请先处理原因。")
            exit $rc
        }

        if ($maxAttempts -gt 0 -and $attempt -ge $maxAttempts) {
            $ts = Get-Date -Format "HH:mm:ss"
            [Console]::Error.WriteLine("[$ts] [结束] 已达到最大重试次数 (${maxAttempts})，仍未分配到 ${Gpu}。")
            exit $rc
        }

        $ts = Get-Date -Format "HH:mm:ss"
        Write-Output "[$ts] 本轮未分配成功（503/超时/机房繁忙），${retryInterval}s 后自动发起下一轮申请..."
        Start-Sleep -Seconds $retryInterval
    }
}

function Invoke-Setup {
    $pyCode = @'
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
'@
    Invoke-ColabExec -Code $pyCode -Timeout "0" -EnvPairs @(
        "REPO_URL=$($script:EffectiveRepoUrl)",
        "REMOTE_DIR=$($script:RemoteDir)"
    )
}

function Invoke-Deploy {
    param([string]$DoPull = "1")

    $pyCode = @'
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
    print("       .\\scripts\\colab_remote.ps1 drivemount  (或 macOS: ./scripts/colab_remote.sh drivemount)", flush=True)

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
    print("[提示] 未检测到 /content/cloudflared，请先运行 setup 或使用本地 SSH 隧道", flush=True)

if pub_url:
    print(f"Console : {pub_url}/?key={api_key}", flush=True)
    print(f"API Base: {pub_url}", flush=True)
    print(f"OpenAPI : {pub_url}/docs", flush=True)
else:
    print("[提示] 尚未从 cloudflared 日志解析到公网域名，可用 logs 命令查看详情。", flush=True)
'@
    Invoke-ColabExec -Code $pyCode -Timeout "0" -EnvPairs @(
        "REPO_URL=$($script:EffectiveRepoUrl)",
        "REMOTE_DIR=$($script:RemoteDir)",
        "REMOTE_PORT=$($script:RemotePort)",
        "API_KEY=$($script:ApiKey)",
        "DO_PULL=$DoPull"
    )
}

function Invoke-Health {
    $pyCode = @'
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
'@
    Invoke-ColabExec -Code $pyCode -Timeout "30" -EnvPairs @(
        "REMOTE_PORT=$($script:RemotePort)"
    )
}

function Invoke-Logs {
    param([string]$Lines = "35")
    if (-not $Lines) { $Lines = "35" }
    $pyCode = @'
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
'@
    Invoke-ColabExec -Code $pyCode -Timeout "30" -EnvPairs @(
        "LOG_LINES=$Lines"
    )
}

function Invoke-Tunnel {
    param([string]$LocalPort = "8000")
    if (-not $LocalPort) { $LocalPort = "8000" }
    $edKey = Join-Path $env:USERPROFILE ".ssh\id_ed25519.pub"
    $ecKey = Join-Path $env:USERPROFILE ".ssh\id_ecdsa.pub"
    if (-not (Test-Path -LiteralPath $edKey) -and -not (Test-Path -LiteralPath $ecKey)) {
        [Console]::Error.WriteLine("提示：使用 SSH 端口转发需本机具备 SSH 密钥，请先执行一次：")
        [Console]::Error.WriteLine('  ssh-keygen -t ed25519 -N "" -f "$env:USERPROFILE\.ssh\id_ed25519"')
        exit 1
    }
    Write-Output "正在建立本地端口转发：http://127.0.0.1:${LocalPort}/ -> Colab($($script:ColabSession)):$($script:RemotePort)"
    Write-Output "按 Ctrl+C 结束转发。"
    $proxyCmd = "`"$($script:ColabBin)`" ssh --proxy-mode -s $($script:ColabSession)"
    & ssh -N `
        -L "127.0.0.1:${LocalPort}:127.0.0.1:$($script:RemotePort)" `
        -o "StrictHostKeyChecking=no" `
        -o "UserKnownHostsFile=NUL" `
        -o "ProxyCommand=$proxyCmd" `
        root@colab
    exit $LASTEXITCODE
}

if ($Command -in @("help", "-h", "--help", "/?")) {
    Show-Help
    exit 0
}

$script:ColabBin = Find-Colab
$arg1 = if ($RestArgs.Count -ge 1) { $RestArgs[0] } else { "" }
$arg2 = if ($RestArgs.Count -ge 2) { $RestArgs[1] } else { "" }

switch ($Command) {
    "version" {
        & $script:ColabBin version
        exit $LASTEXITCODE
    }
    "whoami" {
        & $script:ColabBin whoami
        exit $LASTEXITCODE
    }
    "usage" {
        & $script:ColabBin usage
        exit $LASTEXITCODE
    }
    "sessions" {
        & $script:ColabBin sessions
        exit $LASTEXITCODE
    }
    "status" {
        $sess = if ($arg1) { $arg1 } else { $script:ColabSession }
        & $script:ColabBin status -s $sess
        exit $LASTEXITCODE
    }
    "url" {
        $sess = if ($arg1) { $arg1 } else { $script:ColabSession }
        & $script:ColabBin url -s $sess
        exit $LASTEXITCODE
    }
    "new" {
        Invoke-New -Gpu $arg1
    }
    "attach" {
        $sess = if ($arg1) { $arg1 } else { $script:ColabSession }
        $rc = Invoke-Attach -TargetSession $sess -TargetEndpoint $arg2
        exit $rc
    }
    "drivemount" {
        $mountPath = if ($arg1) { $arg1 } else { "/content/drive" }
        & $script:ColabBin drivemount -s $script:ColabSession $mountPath
        exit $LASTEXITCODE
    }
    "setup" {
        Invoke-Setup
    }
    "deploy" {
        Invoke-Deploy -DoPull "1"
    }
    "restart" {
        Invoke-Deploy -DoPull "0"
    }
    "health" {
        Invoke-Health
    }
    "logs" {
        Invoke-Logs -Lines $arg1
    }
    "tunnel" {
        Invoke-Tunnel -LocalPort $arg1
    }
    "stop" {
        $sess = if ($arg1) { $arg1 } else { $script:ColabSession }
        & $script:ColabBin stop -s $sess
        exit $LASTEXITCODE
    }
    default {
        [Console]::Error.WriteLine("未知子命令: $Command")
        Show-Help | ForEach-Object { [Console]::Error.WriteLine($_) }
        exit 1
    }
}
