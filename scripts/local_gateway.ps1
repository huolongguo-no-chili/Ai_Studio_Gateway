# 本地静默后台启停脚本（Windows PowerShell 版，与 scripts/local_gateway.sh 能力一致）
# 用法：.\scripts\local_gateway.ps1 {start|stop|restart|status|logs [行数]}

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Action = "status",
    [Parameter(Position = 1)]
    [string]$ExtraArg = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$script:Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
try {
    [Console]::OutputEncoding = $script:Utf8NoBom
} catch {
}
$OutputEncoding = $script:Utf8NoBom

$script:ScriptDir = $PSScriptRoot
$script:RepoRoot = Split-Path -Parent $script:ScriptDir

$script:HostAddr = if ($env:HOST) { $env:HOST } else { "127.0.0.1" }
$script:Port = if ($env:PORT) { [int]$env:PORT } else { 8765 }
$script:PidFile = if ($env:PID_FILE) { $env:PID_FILE } else { Join-Path ([System.IO.Path]::GetTempPath()) "ai_studio_gateway_$($script:Port).pid" }
$script:LogFile = if ($env:LOG_FILE) { $env:LOG_FILE } else { Join-Path ([System.IO.Path]::GetTempPath()) "ai_studio_gateway_$($script:Port).log" }

function Find-Python {
    $candidates = New-Object System.Collections.Generic.List[string]
    if ($env:PYTHON_BIN) { $candidates.Add($env:PYTHON_BIN) }
    $candidates.Add((Join-Path $script:RepoRoot ".venv\Scripts\python.exe"))
    $candidates.Add((Join-Path $script:RepoRoot ".venv\bin\python"))
    foreach ($cmdName in @("python", "python3")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) { $candidates.Add($cmd.Source) }
    }

    foreach ($cand in $candidates) {
        if ($cand -and (Test-Path -LiteralPath $cand -PathType Leaf)) {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                $null = & $cand -c "import uvicorn, fastapi" 2>&1
                if ($LASTEXITCODE -eq 0) {
                    return $cand
                }
            } finally {
                $ErrorActionPreference = $prevEap
            }
        }
    }
    return $null
}

function Read-PidFile {
    if (Test-Path -LiteralPath $script:PidFile -PathType Leaf) {
        $raw = (Get-Content -LiteralPath $script:PidFile -Raw -ErrorAction SilentlyContinue)
        if ($raw) {
            $trimmed = $raw.Trim()
            if ($trimmed -match '^\d+$') {
                return [int]$trimmed
            }
        }
    }
    return $null
}

function Test-PidRunning {
    param([Nullable[int]]$TargetPid)
    if ($null -eq $TargetPid) { return $false }
    $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    return ($null -ne $proc)
}

function Find-PortPids {
    $pids = New-Object System.Collections.Generic.List[int]
    try {
        $conns = Get-NetTCPConnection -LocalPort $script:Port -State Listen -ErrorAction SilentlyContinue
        foreach ($c in $conns) {
            if ($c.OwningProcess -gt 0 -and -not $pids.Contains([int]$c.OwningProcess)) {
                $pids.Add([int]$c.OwningProcess)
            }
        }
    } catch {
    }
    return @($pids)
}

function Test-PortReady {
    param([string]$TargetHost, [int]$TargetPort)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $TargetPort, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(300, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Start-Gateway {
    $existingPid = Read-PidFile
    if (Test-PidRunning -TargetPid $existingPid) {
        Write-Output "AI Studio Gateway 已在后台运行 (PID=$existingPid) -> http://$($script:HostAddr):$($script:Port)/"
        return
    }
    Remove-Item -LiteralPath $script:PidFile -Force -ErrorAction SilentlyContinue

    $pyBin = Find-Python
    if (-not $pyBin) {
        [Console]::Error.WriteLine("错误：未找到已安装 fastapi/uvicorn 的 Python 环境，请先安装依赖或指定 PYTHON_BIN。")
        exit 1
    }

    $distIndex = Join-Path $script:RepoRoot "frontend\dist\index.html"
    if (-not (Test-Path -LiteralPath $distIndex -PathType Leaf)) {
        $npmCmd = Get-Command "npm" -ErrorAction SilentlyContinue
        if ($npmCmd) {
            Write-Output "检测到 frontend/dist 尚未构建，正在执行 Vue 3 生产构建..."
            $feDir = Join-Path $script:RepoRoot "frontend"
            if (-not (Test-Path -LiteralPath (Join-Path $feDir "node_modules"))) {
                $env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1"
                & npm --prefix $feDir install --no-audit --no-fund
                if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            }
            & npm --prefix $feDir run build
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
    }

    $logDir = Split-Path -Parent $script:LogFile
    if ($logDir -and -not (Test-Path -LiteralPath $logDir)) {
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    }

    # 使用 DETACHED_PROCESS + CREATE_NO_WINDOW 彻底脱离当前终端会话（通过临时 .py 避免 PowerShell 5.1 命令行引号转义差异）
    $launchCode = @'
import os, subprocess, sys
py_bin, repo_root, host, port, log_file = sys.argv[1:6]
sys.path.insert(0, repo_root)
from app.core.local_access import configure_local_key
configure_local_key(host)
flags = (
    getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
)
with open(log_file, "ab") as lf:
    proc = subprocess.Popen(
        [py_bin, "-m", "uvicorn", "app.main:app", "--host", host, "--port", port, "--no-access-log"],
        cwd=repo_root,
        stdin=subprocess.DEVNULL,
        stdout=lf,
        stderr=subprocess.STDOUT,
        creationflags=flags,
        env=os.environ.copy(),
    )
print(proc.pid)
'@
    $tmpLaunch = Join-Path ([System.IO.Path]::GetTempPath()) ("local_gw_launch_" + [System.Guid]::NewGuid().ToString("N") + ".py")
    try {
        [System.IO.File]::WriteAllText($tmpLaunch, ($launchCode -replace "`r`n", "`n"), $script:Utf8NoBom)
        $newPidText = (& $pyBin $tmpLaunch $pyBin $script:RepoRoot $script:HostAddr "$($script:Port)" $script:LogFile | Out-String).Trim()
    } finally {
        Remove-Item -LiteralPath $tmpLaunch -Force -ErrorAction SilentlyContinue
    }
    if (-not ($newPidText -match '^\d+$')) {
        [Console]::Error.WriteLine("错误：无法获取后台进程 PID：$newPidText")
        exit 1
    }
    $newPid = [int]$newPidText
    [System.IO.File]::WriteAllText($script:PidFile, "$newPid`n", $script:Utf8NoBom)

    $ok = $false
    for ($i = 0; $i -lt 40; $i++) {
        if (-not (Test-PidRunning -TargetPid $newPid)) {
            break
        }
        if (Test-PortReady -TargetHost $script:HostAddr -TargetPort $script:Port) {
            $ok = $true
            break
        }
        Start-Sleep -Milliseconds 200
    }

    if ($ok) {
        # Windows .venv\Scripts\python.exe 为启动器存根，优先记录实际监听端口的 uvicorn 真实 PID
        $portPids = @(Find-PortPids)
        if ($portPids.Count -gt 0) {
            $newPid = $portPids[0]
            [System.IO.File]::WriteAllText($script:PidFile, "$newPid`n", $script:Utf8NoBom)
        }
        Write-Output "AI Studio Gateway 已静默后台启动 (PID=$newPid) -> http://$($script:HostAddr):$($script:Port)/"
        Write-Output "日志文件：$($script:LogFile)"
        return
    }

    [Console]::Error.WriteLine("错误：服务启动失败，最近日志如下：")
    if (Test-Path -LiteralPath $script:LogFile) {
        Get-Content -LiteralPath $script:LogFile -Tail 20 | ForEach-Object { [Console]::Error.WriteLine($_) }
    }
    Remove-Item -LiteralPath $script:PidFile -Force -ErrorAction SilentlyContinue
    exit 1
}

function Stop-Gateway {
    $stopped = $false
    $existingPid = Read-PidFile

    if (Test-PidRunning -TargetPid $existingPid) {
        Stop-Process -Id $existingPid -ErrorAction SilentlyContinue
        for ($i = 0; $i -lt 25; $i++) {
            if (-not (Test-PidRunning -TargetPid $existingPid)) { break }
            Start-Sleep -Milliseconds 200
        }
        if (Test-PidRunning -TargetPid $existingPid) {
            Stop-Process -Id $existingPid -Force -ErrorAction SilentlyContinue
        }
        $stopped = $true
    }
    Remove-Item -LiteralPath $script:PidFile -Force -ErrorAction SilentlyContinue

    foreach ($extraPid in (Find-PortPids)) {
        if (Test-PidRunning -TargetPid $extraPid) {
            Stop-Process -Id $extraPid -Force -ErrorAction SilentlyContinue
            $stopped = $true
        }
    }

    if ($stopped) {
        Write-Output "AI Studio Gateway 已停止 (端口 $($script:Port))"
    } else {
        Write-Output "AI Studio Gateway 当前未运行 (端口 $($script:Port))"
    }
}

function Get-GatewayStatus {
    $existingPid = Read-PidFile
    if (Test-PidRunning -TargetPid $existingPid) {
        Write-Output "状态：运行中 (PID=$existingPid)"
        Write-Output "地址：http://$($script:HostAddr):$($script:Port)/"
        Write-Output "日志：$($script:LogFile)"
        return
    }
    $listenPids = @(Find-PortPids)
    if ($listenPids.Count -gt 0) {
        Write-Output "状态：端口 $($script:Port) 正被进程占用 (PID=$($listenPids -join ' ')，未由 PID 文件托管)"
        return
    }
    Write-Output "状态：已停止 (端口 $($script:Port))"
}

function Show-GatewayLogs {
    param([string]$LinesStr = "50")
    $lines = if ($LinesStr -match '^\d+$') { [int]$LinesStr } else { 50 }
    if (-not (Test-Path -LiteralPath $script:LogFile)) {
        Write-Output "日志文件尚不存在：$($script:LogFile)"
        return
    }
    Get-Content -LiteralPath $script:LogFile -Tail $lines -Encoding UTF8
}

switch ($Action) {
    "start"   { Start-Gateway }
    "stop"    { Stop-Gateway }
    "restart" { Stop-Gateway; Start-Gateway }
    "status"  { Get-GatewayStatus }
    "logs"    { Show-GatewayLogs -LinesStr $ExtraArg }
    default {
        [Console]::Error.WriteLine("用法：.\scripts\local_gateway.ps1 {start|stop|restart|status|logs [行数]}")
        exit 1
    }
}
