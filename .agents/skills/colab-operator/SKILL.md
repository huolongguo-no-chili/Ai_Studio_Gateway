---
name: colab-operator
description: 通过本机 google-colab-cli 与 scripts/colab_remote.sh 远程操控 Google Colab GPU 运行时（部署 AI Studio Gateway、热更新代码、排查日志、查询显存与计算单元）。当用户要求远程管理、部署、重启或诊断 Colab 云端 GPU 网关时激活。
---

# Colab 远程运维技能（AI Studio Gateway）

本技能指导 AI Agent 在反重力（Antigravity）中通过已安装的 `google-colab-cli`（`/Users/soul/.local/bin/colab`）和仓库脚本 `scripts/colab_remote.sh`，安全、无网页地操控远端 Google Colab GPU 会话。

## 1. 费用与开卡强制确认流程（最高优先级）

1. **任何开卡 / 换卡 / 销毁会话，必须先获用户明确确认**：
   - `colab new` / `./scripts/colab_remote.sh new` 会分配按连接时长计费的 GPU（即使空闲也会持续消耗 Colab Pro+ 计算单元）；
   - `colab stop` 会直接销毁云端运行时与临时目录 `/content`；
   - **每次准备开卡或切换显卡前，Agent 必须严格按以下 4 步流程执行，严禁跳过确认直接开卡**：
     1. 先执行只读查询：`./scripts/colab_remote.sh usage` 与 `./scripts/colab_remote.sh sessions`（确认当前剩余计算单元与是否已有存活会话，避免重复开卡）；
     2. 向用户完整展示下方「**Colab GPU 能力与费用参考清单**」，明确标注各卡显存、系统内存、预估费率（CU/hr）及对本项目 6 模型的实际运行能力；
     3. 明确请用户确认：**① 选择哪款显卡（如 `L4` / `G4` / `A100` / `H100` / `T4`）**、**② 是否需要顺便 `git push` 最新代码**；
     4. 收到用户明确回复确认后，立即执行 `./scripts/colab_remote.sh new <GPU>` 进入**持续申请模式**直到成功拿到卡，随后依次完成云盘挂载（`drivemount`）-> `setup` / `deploy` -> `health` 验收并交付控制台与 API 链接。
   - **持续抢卡原则（严禁轻易放弃停止）**：
     - Colab 的 `L4` / `G4` / `A100` / `H100` 申请本就常因机房繁忙返回 `HTTP 503` 或 `ReadTimeout`。用户一旦确认开卡，**严禁试 1~2 次就停止打断用户**。
     - `./scripts/colab_remote.sh new <GPU>` 默认内置持续轮询重试（`COLAB_NEW_MAX_ATTEMPTS=0`，每轮间隔 `8s`），并在每轮申请前先静默检查服务端是否已有在线运行时（若有则自动 `attach` 接管，确保绝不重复多开计费）；仅在遇到 `401/403/412/400` 等硬错误或用户明确叫停时中止。
     - 长时间持续抢卡时应合理设置长等待通知，不频繁打断用户，拿到卡后第一时间推进后续部署。
   - 只读检查（`whoami`、`usage`、`sessions`、`status`、`health`、`logs`）以及在用户授权下对既有会话热更新部署（`deploy`/`restart`）可直接执行。

### Colab GPU 能力与费用参考清单（开卡前必展示）

> 计费基准：Colab 按**运行时连接时长**计费（空闲也会扣费），实际费率随地区库存动态浮动，参考单价约 `\$0.10 / CU`，精确实时消耗速率以开机后 `colab usage` 为准。

| 显卡 (`--gpu`) | 物理显存 (VRAM) | 典型系统内存 (RAM) | 参考费率 (CU/小时) | 本项目 6 模型实测适配能力 | 推荐场景 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`L4`** | **22.5 GB** | **53 GB** | **~2.7 – 4.0**（本账号实测约 `2.73/hr`） | **6 模型全跑通**：Hy-MT3 / ASR / Aligner / BS-RoFormer 极速；FLUX.3 走 `auto_cpu_offload` 稳跑；MiniMax-H3 稳出视频，但在 `VAEDecode` 峰值自动将 UNET 保护性暂存进 RAM（`comfyui:ram_cache`） | 日常开发联调、长时在线网关、综合性价比最高 |
| **`G4`** (RTX PRO 6000) | **96 GB** | 高内存档 (80GB+) | **~6.5 – 11.0**（Pro+ 优先，动态浮动） | **旗舰大显存**：自动开启 ComfyUI `--highvram` 锁显存不卸；MiniMax-H3 768p 长视频与 FLUX.3 2K/4K 零 offload 丝滑直出 | 高频视频渲染、追求全程锁显存不卸、性价比优于 H100 |
| **`A100`** | **40 GB / 80 GB** | **~84 GB** | **~5.3 – 15.0**（视 40G/80G 与高内存动态变化） | **6 模型全速稳跑**：自动开启 `--highvram` 锁显存不卸，视频与生图速度显著快于 L4 | 高速稳定生产出图/出视频、大批量翻译与对齐 |
| **`H100`** | **80 GB** | 高内存档 | **~15.0 – 18.0** | **极限推理速度**：FP8/BF16 最快，自动开启 `--highvram`，费率最高且配额紧俏 | 仅限极高吞吐压测或紧急大批量渲染 |
| **`T4`** | **15 – 16 GB** | 13 GB / 51 GB | **~1.0 – 1.7** | **仅轻模型**：可跑 Qwen3-ASR / Aligner / BS-RoFormer；**跑不动** MiniMax-H3、FLUX.3、Hy-MT3-7B（易 OOM） | 纯音频转写 / 对齐 / 分离且追求最低费率 |

2. **禁止从非交互 Agent 终端运行交互式 TTY 命令**：
   - `colab drivemount`、`colab repl`、`colab auth` 以及不带 `-- <cmd>` 的裸 `colab ssh` 都会等待终端交互输入而挂起或误开新卡。
   - 当需要首次 OAuth 登录或挂载 Google Drive（`/content/drive`）时，须将链接交给用户确认并协助传入授权码（或由用户在本地终端自行执行）。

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
| 申请 GPU 会话（需确认，持续重试） | `./scripts/colab_remote.sh new L4` | 默认持续轮询重试直到分配成功（支持 `T4`/`L4`/`G4`/`A100`/`H100`），每轮前自动防重检查，可用 `COLAB_NEW_MAX_ATTEMPTS` / `COLAB_NEW_RETRY_INTERVAL` 调节 |
| 接管已有云端 GPU 运行时 | `./scripts/colab_remote.sh attach` | 若服务端已有活跃运行时（如网页端已连上或超时后实际分配成功），直接接管绑定为本地 `gateway` 会话 |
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
