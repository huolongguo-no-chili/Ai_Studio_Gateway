---
name: colab-operator
description: 通过 google-colab-cli 与 scripts/colab_remote.{sh,ps1} 远程运维 Google Colab GPU 网关（开卡排队、热更新、查日志、查显存与配额），同时支持 macOS 与 Windows。当用户要求远程管理、部署或诊断 Colab 时激活。
---

# Colab 远程运维技能

工具与跨平台入口（默认会话 `COLAB_SESSION=gateway`，均通过 `uv tool install google-colab-cli` 安装）：

- **macOS / Linux**：`/Users/soul/.local/bin/colab`（或 `~/.local/bin/colab`，已写入 `~/.zshenv`，OAuth2 凭据缓存在 macOS 钥匙串），脚本 `./scripts/colab_remote.sh`。
- **Windows**：`colab.exe`（`uv tool dir --bin`，Scoop 安装时默认位于 `~\scoop\persist\uv\tools\shims\colab.exe`，OAuth2 凭据缓存在 Windows 凭据管理器），PowerShell 使用 `.\scripts\colab_remote.ps1`；Git Bash 亦可使用 `./scripts/colab_remote.sh`（自动禁用 MSYS 路径改写并启用 UTF-8）。

## 1. 开卡与计费红线

1. **开卡/换卡/停卡前必须用户确认**：先执行只读 `usage` + `sessions`，向用户展示下方 GPU 清单，等用户明确选卡确认后再执行 `new` 或 `stop`（只读查询与既有会话 `deploy`/`restart` 可直接执行）。
2. **确认开卡后持续排队直到成功**：Colab 动态池繁忙时不提示“排队中”，而是直接退回 `503`/超时；用户确认目标卡后，必须通过 `./scripts/colab_remote.sh new <GPU>`（Windows PowerShell：`.\scripts\colab_remote.ps1 new <GPU>`）持续轮询（默认 `COLAB_NEW_MAX_ATTEMPTS=0`，间隔 `8s`，每轮前自动检测防重复开卡），严禁试 1~2 次就停止打断用户；仅遇 `401/403/412/400` 硬错误或用户叫停才中止。拿到卡后立即衔接挂盘与部署。
3. **交互命令不盲跑**：首次未登录时运行 `colab whoami` 会自动触发交互式浏览器 OAuth2 授权；`colab drivemount`、`repl`、`auth`（VM 内鉴权）、裸 `ssh` 亦需交互，须引导用户本人确认授权。

## 2. Colab GPU 清单（开卡前必按「型号 / 显存 / 内存 / 价格 / 适配能力」展示）

> 按运行时连接时长计费（空闲也扣费）；参考按 `\$0.10/CU ≈ ¥0.72/CU` 估算，精确费率以开机后 `usage` 为准。

| 型号 | 显存 | 内存 | 价格（每小时参考） | 适配能力 |
| :--- | :--- | :--- | :--- | :--- |
| **`L4`** | 22.5 GB | 53 GB | ~2.7–4.0 CU（实测 `2.73 CU` ≈ ¥2.0/h） | 6 模型全跑通，性价比最高；FLUX.3 与 H3 自动启用受管动态显存（`cuda:auto_offload` / `comfyui:managed_vram`） |
| **`G4`** (RTX PRO 6000) | 96 GB | 80 GB+ | ~6.5–11.0 CU（≈ ¥4.7–7.9/h，Pro+ 优先） | 自动 `--highvram` 锁显存不卸；H3 768p 长视频 & FLUX.3 2K/4K 零 offload |
| **`A100`** | 40 / 80 GB | ~84 GB | ~5.3–15.0 CU（≈ ¥3.8–10.8/h） | 自动 `--highvram` 锁显存不卸，生图/视频与批量推理速度显著快于 L4 |
| **`H100`** | 80 GB | 高内存档 | ~15.0–18.0 CU（≈ ¥10.8–13.0/h） | FP8/BF16 最快，自动 `--highvram`，单位价格最高 |
| **`T4`** | 15–16 GB | 13 / 51 GB | ~1.0–1.7 CU（≈ ¥0.7–1.2/h） | 仅跑 ASR / Aligner / BS-RoFormer；跑不动 H3 / FLUX.3 / Hy-MT3-7B |

## 3. 常用命令（macOS/Git Bash：`./scripts/colab_remote.sh <cmd>`｜Windows PowerShell：`.\scripts\colab_remote.ps1 <cmd>`）

- 只读诊断：`whoami`｜`usage`｜`sessions`｜`status`｜`url`｜`health`｜`logs [行数]`
- 会话控制：`new <GPU>`（持续排队抢卡）｜`attach [会话] [端点]`｜`drivemount`｜`stop`
- 部署运维：`setup`（初始化依赖）｜`deploy`（拉 `origin/main` + 重启网关与隧道并输出公网链接）｜`restart`｜`tunnel [本地端口]`

## 4. 远端执行要点

- 同一会话 `colab exec` 复用同一内核与 `/content`；长命令必带 `--timeout 0`（默认 30s 无输出超时）。
- 远端后台进程（`uvicorn` / `cloudflared`）必须用 `start_new_session=True` + 独立日志文件句柄，确保 `exec` 退出后持续常驻。
- 无 `~/.ssh/id_ed25519.pub` 时统一走 `colab exec`，勿强依赖 `colab ssh`。
