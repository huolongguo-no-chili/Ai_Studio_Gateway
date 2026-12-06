---
name: colab-operator
description: 通过 google-colab-cli 与 scripts/colab_remote.sh 远程运维 Google Colab GPU 网关（开卡排队、热更新、查日志、查显存与配额）。当用户要求远程管理、部署或诊断 Colab 时激活。
---

# Colab 远程运维技能

工具：`/Users/soul/.local/bin/colab`（已写入 `~/.zshenv`，OAuth2 凭据缓存在 macOS 钥匙串）与 `./scripts/colab_remote.sh`（默认会话 `COLAB_SESSION=gateway`）。

## 1. 开卡与计费红线

1. **开卡/换卡/停卡前必须用户确认**：先执行只读 `usage` + `sessions`，向用户展示下方 GPU 清单，等用户明确选卡确认后再执行 `new` 或 `stop`（只读查询与既有会话 `deploy`/`restart` 可直接执行）。
2. **确认开卡后持续排队直到成功**：Colab 动态池繁忙时不提示“排队中”，而是直接退回 `503`/超时；用户确认目标卡后，必须通过 `./scripts/colab_remote.sh new <GPU>` 持续轮询（默认 `COLAB_NEW_MAX_ATTEMPTS=0`，间隔 `8s`，每轮前自动检测防重复开卡），严禁试 1~2 次就停止打断用户；仅遇 `401/403/412/400` 硬错误或用户叫停才中止。拿到卡后立即衔接挂盘与部署。
3. **交互命令不盲跑**：`colab drivemount`、`repl`、`auth`、裸 `ssh` 需交互，须引导用户本人确认授权。

## 2. Colab GPU 显存、能力与费用清单（开卡前必展示）

> 按运行时连接时长计费（空闲也扣费），约 `\$0.10/CU`，实时费率以开机后 `usage` 为准。

| 显卡 | 显存 (VRAM) | 典型内存 (RAM) | 参考费率 (CU/hr) | 本项目 6 模型运行能力 |
| :--- | :--- | :--- | :--- | :--- |
| **`L4`** | 22.5 GB | 53 GB | ~2.7–4.0（实测 `2.73`） | 6 模型全跑通，性价比最高；H3 解码峰值自动移回 RAM 缓存（`comfyui:ram_cache`） |
| **`G4`** (RTX PRO 6000) | 96 GB | 80 GB+ | ~6.5–11.0（Pro+ 优先） | 自动 `--highvram` 锁显存不卸；H3 768p 长视频与 FLUX.3 2K/4K 零 offload |
| **`A100`** | 40 / 80 GB | ~84 GB | ~5.3–15.0 | 自动 `--highvram` 锁显存不卸，生图/视频与批量推理速度显著快于 L4 |
| **`H100`** | 80 GB | 高内存档 | ~15.0–18.0 | FP8/BF16 最快，自动 `--highvram`，费率最高 |
| **`T4`** | 15–16 GB | 13 / 51 GB | ~1.0–1.7 | 仅适合 ASR / Aligner / BS-RoFormer；跑不动 H3 / FLUX.3 / Hy-MT3-7B |

## 3. 常用命令（`./scripts/colab_remote.sh <cmd>`）

- 只读诊断：`whoami`｜`usage`｜`sessions`｜`status`｜`url`｜`health`｜`logs [行数]`
- 会话控制：`new <GPU>`（持续排队抢卡）｜`attach [会话] [端点]`｜`drivemount`｜`stop`
- 部署运维：`setup`（初始化依赖）｜`deploy`（拉 `origin/main` + 重启网关与隧道并输出公网链接）｜`restart`｜`tunnel [本地端口]`

## 4. 远端执行要点

- 同一会话 `colab exec` 复用同一内核与 `/content`；长命令必带 `--timeout 0`（默认 30s 无输出超时）。
- 远端后台进程（`uvicorn` / `cloudflared`）必须用 `start_new_session=True` + 独立日志文件句柄，确保 `exec` 退出后持续常驻。
- 无 `~/.ssh/id_ed25519.pub` 时统一走 `colab exec`，勿强依赖 `colab ssh`。
