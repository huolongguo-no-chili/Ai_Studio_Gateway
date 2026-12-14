# AI Studio Gateway 项目约束

## 1. 云端落盘与推理契约

模型路径与文件名固定，默认根目录为 `AI_STUDIO_DRIVE_DIR=/content/drive/MyDrive/AI_Studio`。

| 模型 ID           | 目录                         | 强制约束                                                                                                                                                                 |
|:--------------- |:-------------------------- |:-------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `minimax_h3`    | `models/minimax_h3/`       | 固定 `fl2va` 5 件套（见 `app/config.py`），走本地无头 ComfyUI `127.0.0.1:8188`。                                                                                                   |
| `flux3_klein`   | `models/flux3_klein/`      | 根目录单文件 `model.safetensors` + `ae.safetensors`；保留 `app/services/flux3_klein.py` 内置 `convert_flux2_vae_state_dict`；移除 `prompt_upsampler`，开启 `enable_auto_cpu_offload`。 |
| `hy_mt3`        | `models/hy_mt3/Hy-MT3-7B/` | 支持单条/批量、术语表、上下文与 `plain/srt/json/html/markdown` 结构锁定。                                                                                                                |
| `qwen3_asr`     | `models/qwen3_asr/`        | 隔离运行在 `/content/asr_venv/bin/python`（Python 3.12）常驻守护进程 `app/workers/asr_daemon.py`，禁合并主环境。                                                                          |
| `qwen3_aligner` | `models/qwen3_aligner/`    | 复用上述 Python 3.12 守护进程，严格校验官方 11 语言，不得重跑 ASR 改写原词。                                                                                                                    |
| `bs_roformer`   | `models/separation/`       | `model_bs_roformer_ep_317_sdr_12.9755.{ckpt,yaml}`；`Separator` 参数须按 `inspect.signature` 过滤；入驻内存须纯 CPU 加载。                                                            |

## 2. 四级纯手动多模型调度与防超时

- 资源按云盘、SSD、内存、显存逐级手动加载。加载不得跳级或直接读取云盘 FUSE，资源传输途中不可取消。
  - `Google Drive 云盘` → 手动「拉取到磁盘」（`POST /api/v1/system/disk/sync`，4 并发流式拉取至本地高速 SSD `/content/model_cache/<model_id>`，带实时进度/速率/ETA，拉取时原位锁定按钮；落盘后默认显示绿色「已落盘」，未驻留 RAM/VRAM 时鼠标悬浮变红触发 `/disk/clear` 手动清缓存）；
  - `本地高速 SSD` → 手动「入驻内存」（`POST /api/v1/system/ram/preload`）；未拉取到本地 SSD 前，入驻内存与加载显存均被严格禁用（后端抛 `409 local_disk_not_ready`）；
  - `系统内存 RAM` → 手动「加载显存」（`POST /api/v1/system/vram/preload`）；模型未在 RAM 时返回 `409 ram_required`；显存卸下（`POST /api/v1/system/vram/unload`）默认 `keep_in_ram=True` 安全退回系统内存保留。
- RAM 和 VRAM 均允许多个模型同时驻留，不限制模型数量，也不自动卸载。余量不足时返回 `409` 并列出占用模型，由用户手动「退回内存」或「卸载内存」。推理时目标模型未在 GPU 显存中则返回 `409`，不隐式加载或切换模型。
- **物理探针防假状态**：6 模型均须注册 `state_probe`；`health`/`models` 先执行 `vram_manager.reconcile_all_states()` 并透出 `vram_models`、`ram_models`、`device_detail` 与 `disk_ops`；`preload`/`preload_ram` 加载后须经探针验收，未生效直接抛 `500`；单模型「未加载 / 内存常驻 / 显存驻留」严格三态互斥。
- **按卡型核验显存就绪**。FLUX.3 在总显存达到 `36 GiB` 时核验全量 CUDA 驻留，低于 `36 GiB` 启用受管显存（核验三个组件的 CUDA 迁移钩子）；MiniMax-H3（5 件套权重约 `42.9 GiB`）在总显存达到 `48 GiB`（如 A100 80G / H100 80G / G4 96G）时启用 ComfyUI `--highvram` 全量 CUDA 驻留，低于 `48 GiB`（如 L4 22.5G / A100 40G）使用受管显存（核验本进程已激活的权重句柄）。探针同时返回物理设备字节分布；显式退回 RAM 后，下一次推理必须重新手动激活。
- **零阻塞、防隧道超时与任务可中断**：Drive FUSE 检查带 60s 缓存并走 `run_in_threadpool`；资源装卸走 `async_mode: true`（202 + 2s 轮询，实时回报 `progress_pct`）；Web 控制台 6 模型默认 `sync: false` 避开 Cloudflare 100s 超时（不改后端 REST 默认值）；支持 `POST /api/v1/tasks/{task_id}/cancel` 停止排队中或运行中任务（ComfyUI `/interrupt`、FLUX.3 步间回调、Hy-MT3 `StoppingCriteria`、音频检查点）；动态解析 `X-Forwarded-Proto`/`Host` 拼装带鉴权的产物与轮询链接。
- **海外 PostgreSQL 17 规范化持久化与非结构化媒体零入库**：6 模型全部同步（`record_sync`）与异步（`submit`）推理任务统一持久化写入海外 PostgreSQL（`gateway_nodes`、`inference_tasks`、`task_timeline_events` 三表，不设 200 条淘汰上限，不记录资源装卸动作）；生成的视频、图片、分离音频等非结构化二进制流或大体积 Base64 不写入数据库，非结构化媒体仅在生成当次算力实例会话内供预览与及时下载（实例释放后自动标为 `media_available: false` 并友好提示）。

## 3. Vue 3 前端核心规范

- 独立 `frontend/` 工程（`Vue 3.5 + TypeScript + Vite 6 + Pinia + Vue Router 4`），构建至 `frontend/dist`；锁定 `html, body, #app` 为 `100dvh; overflow: hidden` ，避免外层整页滚动；Google Gemini / Material 3 蓝白灰体系，保留原厂 SVG Logo、`92px` 常驻无红点左侧栏；全站**零箭头按钮**、**零原生 `<input type="file">`**；`/` 与 `/assets/*` 保持 `Cache-Control: no-cache`。
- 总览卡片与工作台顶栏统一复用固定三槽等宽 `<ResourceCapsuleGroup />`（原位渐变进度条，**0px 布局偏移**，不在组件外另加进度框，以免卡片变形）；右侧参数栏滚动区采用纯块级 `display: block; overflow-y: auto` 配合无 `overflow: hidden` 裁剪的 `<ParamAccordion />`，确保展开「次要参数」100% 完整可滚到底。
- 任务队列支持服务端过滤与标准页码分页，每行操作列均提供「详情」弹窗（点击遮罩/`Esc` 关闭、切换归零滚动条、运行中 2s 自动刷新），内嵌 4 格摘要、产物直接预览（含 H3 `<video controls>` 播放与会话释放优雅提示）、纵向时间线；**所有 JSON 一律用 `.md-code-block` Markdown 规范代码框**（`json` 徽标 + 先 HTML 转义防 XSS 高亮 + 一键复制）。

## 4. 本地服务与 Colab 运维

- 本地服务统一通过 `./scripts/local_gateway.sh`（macOS、Linux、Git Bash）或 `.\scripts\local_gateway.ps1`（Windows PowerShell）执行 `start|stop|restart|status|logs`。不用会话后台任务、`IsDaemon: true` 或前台阻塞运行 `uvicorn`。验收后无常驻需求时执行 `stop`。
- 远程操作见 [Colab 运维](.agents/skills/colab-operator/SKILL.md)。开卡、换卡、停卡涉及计费和会话状态，须经用户明确确认。
