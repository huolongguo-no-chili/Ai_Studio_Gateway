# AGENTS.md — AI Studio Gateway 项目开发与运维准则

本文件定义了 **AI Studio Gateway** 仓库的架构红线、运行时约束、前端视觉规范、本地静默启动规范与提交标准。任何在本仓库工作的 AI Agent 与开发者均须严格遵守。

---

## 1. 项目概览与目录结构

本项目是面向云端单卡 GPU（Google Colab L4 22.5 GB / A100 40–80 GB / G4 96 GB，经由 Cloudflare Tunnel 暴露公网 HTTPS）的 **6 模型独立 REST API 网关与可视化调度控制台**。

```text
app/
├── main.py                 # FastAPI 主入口、静态挂载、Cache-Control: no-cache 中间件
├── config.py               # 环境变量与 6 模型磁盘落盘路径/文件契约（带 60s 缓存）
├── auth.py                 # API Key 鉴权与 Cloudflare 反向代理动态 URL 构建
├── errors.py               # 统一错误响应结构 {error: {code, message, details}}
├── core/
│   ├── vram_manager.py     # GPU 显存(VRAM) + 系统内存(RAM) 双层调度与物理探针纠偏
│   ├── task_manager.py     # 统一任务队列、同步/异步全链路审计、时间线与资源快照
│   ├── media.py            # JSON / Multipart / URL / Base64 双协议输入解析
│   └── subtitles.py        # 词/字时间戳分句与 SRT/VTT 导出
├── schemas/                # 6 个模型及系统级 Pydantic v2 Schema
├── routers/                # 系统管理路由 + 6 个独立模型业务路由
├── services/               # 6 个模型底层推理、装卸与物理状态探针实现
├── workers/
│   └── asr_daemon.py       # Python 3.12 隔离环境常驻 JSON-RPC 守护进程
└── static/                 # Google Gemini / Material 3 控制台 (index.html / styles.css / specs.js / app.js)
scripts/
├── setup_colab.sh          # Colab 一键依赖与隔离环境初始化
├── local_gateway.sh        # 本地静默后台启停管理脚本（唯一推荐本地启动方式）
└── colab_remote.sh         # Google Colab CLI 远程免网页运维与部署脚本
.agents/skills/
└── colab-operator/SKILL.md # 项目级 Colab CLI 远程运维 Skill（反重力自动发现）
```

---

## 2. 不可变更的云端落盘与推理契约

默认根目录 `AI_STUDIO_DRIVE_DIR=/content/drive/MyDrive/AI_Studio`，严禁擅自修改以下真实落盘路径与文件名：

| 模型 ID | 目录 | 强制运行与加载契约 |
| :--- | :--- | :--- |
| `minimax_h3` | `models/minimax_h3/` | 固定使用 **`fl2va`** 套件（`minimax_h3_fl2va_pruned_int8_convrot.safetensors`、`qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`、`minimax_h3_video_vae_fp16.safetensors`、`minimax_h3_audio_vae_fp32.safetensors`、`minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors`），经本地无头 ComfyUI `127.0.0.1:8188` 驱动。 |
| `flux3_klein` | `models/flux3_klein/` | 根目录单文件 `model.safetensors` + `ae.safetensors`；必须保留 `app/services/flux3_klein.py` 内置官方 `convert_flux2_vae_state_dict` 键映射（不可依赖 `diffusers.loaders.single_file_utils` 不存在的导出）；移除 `prompt_upsampler` 并启用 `ComponentsManager.enable_auto_cpu_offload`。 |
| `hy_mt3` | `models/hy_mt3/Hy-MT3-7B/` | 支持单条与批量翻译、术语表、上下文及 `plain/srt/json/html/markdown` 结构锁定。 |
| `qwen3_asr` | `models/qwen3_asr/` | 必须隔离运行在 `/content/asr_venv/bin/python`（Python 3.12）常驻守护进程 `app/workers/asr_daemon.py`，禁止合并进主环境依赖。 |
| `qwen3_aligner` | `models/qwen3_aligner/` | 复用上述 Python 3.12 隔离守护进程，严格校验官方 11 语言，绝不重跑 ASR 改写原词。 |
| `bs_roformer` | `models/separation/` | `model_bs_roformer_ep_317_sdr_12.9755.{ckpt,yaml}`；实例化 `Separator` 时须用 `inspect.signature` 动态过滤参数以免疫小版本差异；入驻内存须纯 CPU 加载，不得触碰 CUDA。 |

---

## 3. 显存 / 内存双层调度与防假状态铁律

1. **杜绝假驻留与摆设按钮**：
   - 每个模型必须注册真实 `state_probe`，通过检测底层进程存活、PyTorch 权重张量实际设备（`cuda` / `cpu`）或 ComfyUI `/system_stats` 实时显存占用返回物理状态。
   - `GET /api/v1/system/health` 与 `GET /api/v1/system/models` 必须先执行 `vram_manager.reconcile_all_states()` 自动纠偏，并透出 `device_detail`。
   - `preload()` 与 `preload_ram()` 加载完毕必须经探针后置验收，未真实生效直接抛 `500` 报错，不得假成功。
   - 单模型严格遵循「未加载 / 内存常驻 / 显存驻留」**三态互斥**，严禁同时点亮两个驻留徽章。
2. **ComfyUI 显存按卡容量自适应**：
   - 总显存 `≥ 36 GB`（如 A100 40G/80G、G4 96G）启动 ComfyUI 自动追加 `--highvram` 锁死显存不卸；
   - 中等显存（如 L4 22.5 GB）严禁强开 `--highvram` 以防 124 帧 `VAEDecode` 峰值 OOM；若 ComfyUI 在解码期间将主 UNET 保护性移回 CPU RAM（`torch_vram < 3.0 GB`），探针须如实报告 `in_ram=True`（`comfyui:ram_cache`）。
3. **事件循环零阻塞**：
   - Google Drive FUSE 磁盘检查必须带 TTL 缓存（60s）并放入 `run_in_threadpool` 执行，严禁在 `async def` 主循环同步遍历云盘路径。
   - 所有显存/内存装卸按钮统一走 `async_mode: true`（10ms 返回 `202` + 前端 2s 轮询秒表），防止 Cloudflare Tunnel 100 秒超时。

---

## 4. Cloudflare Tunnel 防超时与任务全链路审计

1. **控制台默认异步**：
   - Web 控制台（`app/static/app.js`）全部 6 个模型默认采用异步队列模式（`sync: false`）+ 轮询，彻底避免冷启动加载超过 Cloudflare 免费隧道 100 秒上限引发 `524 / context canceled`。
   - 后端 REST API 的 `sync` 默认值与响应格式保持不变，不破坏外部调用方契约。
2. **全链路任务留痕**：
   - 异步任务与同步调用（经 `task_manager.record_sync`）均须落入统一任务队列，完整记录：`endpoint`、`mode`（`async`/`sync`）、脱敏后的 `request_details`（Base64 自动替换为体积摘要，禁止塞入 MB 级原始载荷）、细分阶段 `timeline`、`vram_snapshot`（执行前后显存/内存对比）及 `result` / `error`。
3. **反向代理与鉴权**：
   - 禁止硬编码域名或端口；产物下载与轮询链接必须经 `build_base_url()` / `build_file_url()` 动态读取 `X-Forwarded-Proto` 与 `X-Forwarded-Host` 并附带鉴权参数。

---

## 5. 前端界面与交互设计规范

- **视觉体系**：统一 Google Gemini / Material 3 蓝白灰极简美学，保留原厂 SVG Logo、左侧 `92px` 常驻无红点导航栏；全站**零箭头按钮**、**零丑陋原生 `<input type="file">`**。
- **任务队列与详情弹窗**：
  - 表格每条任务（排队/运行/成功/失败）的操作列必须提供「详情」入口，点击打开与全站风格一致的 Gemini 弹窗（支持点击遮罩或 `Esc` 关闭，切换任务时重置滚动条到顶部，运行中每 2 秒自动实时刷新）。
  - 弹窗内必须完整呈现：4 格摘要卡（接口 / 耗时 / 显存变化 / 内存变化）、**产物直接预览**（MiniMax-H3 `<video controls>` 视频内嵌播放 + 下载、FLUX.3 图像网格 + 送 H3 首帧、BS-RoFormer 音轨试听、Hy-MT3 译文、Qwen3-ASR/Aligner 正文与时间戳/SRT/VTT 导出、失败红底报错横幅）、纵向过程时间线。
  - **所有 JSON 内容一律使用 Markdown 规范代码框**（`.md-code-block`）：带 `json` 语言徽标、暗底安全语法高亮（先整体 `esc()` 防 XSS 再着色）、折叠开关与一键「复制 JSON」按钮。
- **防陈旧缓存**：`/` 与 `/assets/*` 保持 `Cache-Control: no-cache`。

---

## 6. 本地服务静默启动与验证规范（严格遵守）

1. **严禁使用对话持久化后台任务挂起本地服务**：
   - 本地预览/测试启停**严禁**使用 `IsDaemon: true` 或前台阻塞运行 `uvicorn`（避免对话框长期显示 `1 task running`）。
   - **必须统一使用仓库自带静默脚本**（内部采用 `start_new_session=True` + `close_fds=True` 彻底脱离会话并立即退出命令）：
     ```bash
     ./scripts/local_gateway.sh start    # 静默后台启动（默认 127.0.0.1:8765）
     ./scripts/local_gateway.sh status   # 查看状态与 PID
     ./scripts/local_gateway.sh logs 80  # 查看日志
     ./scripts/local_gateway.sh restart  # 静默重启
     ./scripts/local_gateway.sh stop     # 优雅停止并释放端口
     ```
   - 调试或验收结束后，若用户未明确要求保持本地常驻，应主动执行 `./scripts/local_gateway.sh stop` 保持环境整洁。
2. **必要验证**：
   - Python 改动：执行 `python3 -m py_compile ...` 与自动化回归测试（Schema、双层资源调度与探针纠偏、全路由鉴权与同步/异步任务审计）。
   - 前端改动：执行 `node --check app/static/specs.js app/static/app.js`，涉及 UI 变更时优先使用内置浏览器测试工具验收（0 控制台报错、0 失败请求、排版与交互正常）。

---

## 7. Google Colab CLI 远程运维与防误扣费红线

本项目已接入官方 `google-colab-cli`（`/Users/soul/.local/bin/colab`）并配套封装了 [scripts/colab_remote.sh](scripts/colab_remote.sh) 与项目级 Skill [.agents/skills/colab-operator/SKILL.md](.agents/skills/colab-operator/SKILL.md)，可免开网页直接部署与诊断云端 GPU 网关：

1. **计算单元防误耗与开卡标准流程（铁律）**：
   - 严禁 Agent 在**未经用户明确确认**的情况下执行 `new`（创建新计费 GPU 会话）、切换显卡型号或 `stop`（销毁现有运行时）。
   - **每次准备开卡（或换卡）前必须严格走标准确认流程**：
     1. 先执行只读查询 `./scripts/colab_remote.sh usage` 与 `sessions`，核实剩余计算单元及是否已有存活运行时；
     2. 向用户展示完整的 **Colab GPU 能力与费用对比清单**（包含 `T4` / `L4` / `G4` / `A100` / `H100` 的显存、内存、预估每小时计算单元费率与对本项目 6 模型的运行能力）；
     3. 必须等待用户**明确选定显卡并确认开卡**后，方可执行开卡。
   - **确认开卡后必须持续重试申请（严禁遇 503/超时轻易中止）**：
     - Colab 高配 GPU（`L4` / `G4` / `A100` / `H100`）动态资源池申请本身经常出现 `HTTP 503`、`ReadTimeout` 或机房暂时繁忙。
     - 一旦用户已明确确认目标显卡，Agent **不得试 1~2 次失败就自动停止或反复打断用户**；必须直接通过 `./scripts/colab_remote.sh new <GPU>` 进入持续重试模式（默认 `COLAB_NEW_MAX_ATTEMPTS=0` 持续轮询，每轮前自动检测服务端防重复开卡，若已有实例则自动 `attach` 接管），仅在遇到鉴权/配额/无权限等硬错误（`401`/`403`/`412`/`400`）或用户明确叫停时才终止。
     - 拿到卡后一气呵成衔接云盘挂载（`drivemount`）与 `setup` / `deploy` / `health` 验收。
   - 只读诊断命令（`whoami`、`usage`、`sessions`、`status`、`health`、`logs`）及经用户确认的热更新（`deploy`、`restart`）可直接执行。
2. **禁止在无 TTY 终端运行交互命令**：
   - `colab drivemount`、`colab repl`、`colab auth`、裸 `colab ssh` 均依赖终端交互，必须交由用户本人在本地终端执行（首次 OAuth2 授权与 Google Drive 挂载均由用户亲自完成）。
3. **长任务与后台进程规范**：
   - 直接调用 `colab exec` 执行依赖安装或部署时必须传 `--timeout 0`（避免默认 30s 无输出超时）；
   - 远端启动 `uvicorn` 与 `cloudflared` 须使用 `start_new_session=True` + 独立日志文件句柄，确保 `colab exec` 退出后服务稳定常驻。

---

## 8. 协作流程、语言与 Git 提交规范

1. **语言规范**：所有思考规划、交互回复、代码注释与项目文档默认始终使用**简体中文**。
2. **格式与代理策略**：
   - 规划列表使用 `Phase X-X`，执行计划使用 `No.A-1`、`No.A-2`、`No.B-1`。
   - 业务开发与后端验证由主代理直接完成（默认不派生业务子代理）；图像生成/检查任务使用全新隔离子代理，且模型查看或上传图像前须先在本地确认体积 `≤ 100 KB`（超限先生成符合限制的副本并保留原图）。
   - 新增功能或实质功能变更前，先检索积极维护的开源实现参考成熟设计，避免造轮子或引入不兼容代码。
3. **Git 提交规范**：
   - 每项需求全部完成并验证通过后**统一提交一次**，子任务不分别提交。
   - 提交信息使用 `<type>: <中文描述>`（不写序号或版本号，例如 `feat: ...`、`fix: ...`、`chore: ...`、`docs: ...`）；版本按 SemVer 仅在发版前升级。
   - 仓库位于外接磁盘，提交前务必检查 `git status`，严禁将 `._*`、`.DS_Store`、`*.log` 等临时/元数据文件纳入暂存区；未获用户明确要求不主动执行 `git push`。
   - 交付时清晰说明**已验证的结果**与**仍待云端 Colab GPU 实机验证的部分**。
