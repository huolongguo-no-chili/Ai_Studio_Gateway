---
name: colab-operator
description: 通过本机 google-colab-cli 与 scripts/colab_remote.sh 远程操控 Google Colab GPU 运行时（部署 AI Studio Gateway、热更新代码、排查日志、查询显存与计算单元）。当用户要求远程管理、部署、重启或诊断 Colab 云端 GPU 网关时激活。
---

# Colab 远程运维技能（AI Studio Gateway）

本技能指导 AI Agent 在反重力（Antigravity）中通过已安装的 `google-colab-cli`（`/Users/soul/.local/bin/colab`）和仓库脚本 `scripts/colab_remote.sh`，安全、无网页地操控远端 Google Colab GPU 会话。

## 1. 费用与安全红线（最高优先级）

1. **禁止未经用户确认擅自开卡、换卡或销毁会话**：
   - `colab new` / `./scripts/colab_remote.sh new` 会分配计费 GPU（消耗 Colab Pro+ 计算单元）；
   - `colab stop` 会直接销毁云端运行时与临时目录 `/content`；
   - **以上涉及创建、切换显卡型号（尤其 `A100`/`H100`/`G4`）或销毁会话的操作，执行前必须先获得用户明确确认**。
   - 只读检查（`whoami`、`usage`、`sessions`、`status`、`health`、`logs`）以及在用户授权下对既有会话热更新部署（`deploy`/`restart`）可直接执行。
2. **禁止从非交互 Agent 终端运行交互式 TTY 命令**：
   - `colab drivemount`、`colab repl`、`colab auth` 以及不带 `-- <cmd>` 的裸 `colab ssh` 都会等待终端交互输入而挂起或误开新卡。
   - 当需要首次 OAuth 登录或挂载 Google Drive（`/content/drive`）时，必须将单行命令发给用户在自己的终端里执行。

## 2. 认证与环境说明

- CLI 路径：优先 `colab`（已通过 `uv tool update-shell` 写入 `~/.zshenv`），兜底 `~/.local/bin/colab`。
- 认证策略：默认 `--auth=oauth2`（无需 `gcloud`），首次由用户在终端运行只读命令（如 `./scripts/colab_remote.sh usage` 或 `colab sessions`）完成浏览器 OAuth2 授权，刷新令牌自动缓存在 macOS 钥匙串（`keyring`），后续终端调用自动复用。
- 验证登录：`./scripts/colab_remote.sh whoami` 或 `./scripts/colab_remote.sh usage`。

## 3. 核心运维命令（优先使用 `scripts/colab_remote.sh`）

默认会话名 `COLAB_SESSION=gateway`，默认显卡 `COLAB_GPU=L4`，可通过环境变量覆盖：

| 场景 | 命令 | 说明 |
| :--- | :--- | :--- |
| 查看账号与配额 | `./scripts/colab_remote.sh usage` | 检查当前账号剩余计算单元与消耗速率 |
| 查看云端活跃会话 | `./scripts/colab_remote.sh sessions` | 列出全部在线 Colab 运行时（确认是否已有存活会话） |
| 查看当前会话状态 | `./scripts/colab_remote.sh status` | 查看显卡型号、空闲/繁忙状态 |
| 申请 GPU 会话（需确认） | `./scripts/colab_remote.sh new L4` | 支持 `T4`/`L4`/`G4`/`A100`/`H100` |
| 挂载云盘（用户本人执行） | `./scripts/colab_remote.sh drivemount` | 将 Google Drive 挂至 `/content/drive` |
| 网页附着同一 VM | `./scripts/colab_remote.sh url` | 打印附着现有运行时的浏览器链接，不另开卡 |
| 初始化全套依赖 | `./scripts/colab_remote.sh setup` | 拉库并运行 `scripts/setup_colab.sh`（内置 `--timeout 0`） |
| 拉新代码并重启网关 | `./scripts/colab_remote.sh deploy` | `git reset --hard origin/main` + 重启 `uvicorn` & `cloudflared` 并打印公网地址 |
| 仅重启网关与隧道 | `./scripts/colab_remote.sh restart` | 不重新拉代码，快速重启服务 |
| 远端健康与 6 模型物理状态 | `./scripts/colab_remote.sh health` | 直接探测远端 `127.0.0.1:8000` 健康度与 6 模型 `in_vram`/`in_ram`/`device_detail` |
| 一次抓取三类日志 + 显存 | `./scripts/colab_remote.sh logs 50` | 拉回 `nvidia-smi`、`api_server.log`、`comfyui.log`、`cloudflared.log` |
| 释放 GPU 停止计费（需确认） | `./scripts/colab_remote.sh stop` | 优雅关闭当前会话 |

## 4. 直接调用 `colab exec` 的关键注意事项

- **内核状态持久**：同一会话中多次 `colab exec -s <name>` 复用同一个 IPython 内核与 `/content` 目录。
- **长耗时命令必须关闭空闲超时**：`colab exec` 默认 30 秒无输出即超时退出；安装依赖、加载权重或部署脚本必须加 `--timeout 0`。
- **后台守护进程必须脱离会话**：在远端启动 `uvicorn` 或 `cloudflared` 时，须使用 `subprocess.Popen(..., start_new_session=True, stdin=subprocess.DEVNULL, close_fds=True)` 并把输出重定向到日志文件，确保 `colab exec` 返回后服务继续常驻。
- **SSH 密钥兜底**：若本机无 `~/.ssh/id_ed25519.pub`，请始终走 `colab exec` 执行 Python 脚本，不要强依赖 `colab ssh`。
