# Colab 远程运维

默认会话为 `COLAB_SESSION=gateway`。macOS、Linux 和 Git Bash 使用 `./scripts/colab_remote.sh <命令>`，Windows PowerShell 使用 `.\scripts\colab_remote.ps1 <命令>`。Git Bash 脚本处理 MSYS 路径改写和 UTF-8。

## 按任务选择命令

- 查询账号、配额或会话用 `whoami`、`usage`、`sessions`。查询状态、网页链接、显存或日志用 `status`、`url`、`health`、`logs [行数]`。
- 开卡、换卡、停卡见 [GPU 选型与计费](gpu.md)。绑定现有实例用 `attach [会话] [端点]`，挂载云盘用 `drivemount`。
- 初始化依赖用 `setup`。已授权的部署用 `deploy`，它会同步 `origin/main`，重启网关和 Cloudflare 公网隧道并输出公网链接。仅重启用 `restart`，不拉取代码。端口转发用 `tunnel [本地端口]`。
- 部署或重启后核对目标会话与网关健康状态。查询请求不包含对外发布授权。

## 登录与故障排查

- 命令行工具为 `google-colab-cli`，安装入口为 `uv tool install google-colab-cli`。macOS 默认使用 `~/.local/bin/colab`，Windows 用 `uv tool dir --bin` 定位 `colab.exe`。OAuth2 凭据分别由 macOS 钥匙串和 Windows 凭据管理器保管。
- 首次未登录的 `whoami` 可能打开 OAuth2 授权页。`drivemount`、`repl`、虚拟机内 `auth` 和交互式 `ssh` 涉及本人授权，由用户完成。
- 同一会话的 `colab exec` 复用内核与 `/content`。长命令使用 `--timeout 0`，避免默认 30 秒无输出超时。缺少 `~/.ssh/id_ed25519.pub` 时使用 `colab exec`。
- 远程 `uvicorn` 和 `cloudflared` 通过 `start_new_session=True` 和独立日志句柄运行，避免随 `exec` 退出。
