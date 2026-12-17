# Google Colab 部署手册

[返回首页](../README.md) · [打开 Colab 笔记本](https://colab.research.google.com/github/huolongguo-no-chili/Ai_Studio_Gateway/blob/main/doc/colab.ipynb) · [管理密钥](#管理密钥) · [保留任务历史](#保留任务历史) · [重启与更新](#重启与更新) · [排查问题](#排查问题)

首页的三个单元格负责挂盘、安装和启动。本页说明如何准备模型与可选配置。代码示例使用同一笔记本里的 `root`、`runtime` 和 Python 导入，标明了各自的执行时机。

## 模型文件清单

默认根目录 `AI_STUDIO_DRIVE_DIR` 是 `/content/drive/MyDrive/AI_Studio`，对应 Google Drive「我的云端硬盘 / AI_Studio」。**只创建需要的模型目录**。表中路径相对于根目录，点击模型名可查看上游文件及访问条件。

| 上游文件 | Drive 相对目录 | 需要保留的内容 |
| --- | --- | --- |
| [MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main) | `models/minimax_h3/` | 只需下方 `fl2va` 五件套，保留四个子目录 |
| [FLUX.3 Image Klein](https://huggingface.co/black-forest-labs/flux-3-image-klein/tree/main) | `models/flux3_klein/` | 先在模型页申请访问。使用根目录单文件权重，保留本地组件和配置 |
| [Hy-MT3-7B](https://huggingface.co/tencent/Hy-MT3-7B/tree/main) | `models/hy_mt3/Hy-MT3-7B/` | 完整模型目录，含分词器、配置、分片索引和全部分片 |
| [Qwen3-ASR-1.7B](https://huggingface.co/Qwen/Qwen3-ASR-1.7B/tree/main) | `models/qwen3_asr/` | 将完整模型目录的内容直接放在这里，包括处理器、分词器和权重 |
| [Qwen3-ForcedAligner-0.6B](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B/tree/main) | `models/qwen3_aligner/` | 同样直接放入完整内容，`config.json` 应在本层 |
| [BS-RoFormer Viperx-1297](https://github.com/nomadkaraoke/python-audio-separator/releases/tag/model-configs) | `models/separation/` | 下方同名 `.ckpt` 和 `.yaml` 文件，可对照[上游校验值](https://github.com/nomadkaraoke/python-audio-separator/blob/main/audio_separator/model-checksums.json) |

### 需要精确匹配的路径

以下列出 H3 和分离模型需要的全部文件，以及 FLUX 的基础文件。目录名区分大小写。特别注意 H3 的主权重名包含 `fl2va`，配套 LoRA 名包含 `fl2v`。

```text
AI_Studio/models/
├── minimax_h3/
│   ├── diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors
│   ├── text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors
│   ├── vae/minimax_h3_video_vae_fp16.safetensors
│   ├── vae/minimax_h3_audio_vae_fp32.safetensors
│   └── loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors
├── flux3_klein/
│   ├── model.safetensors
│   ├── ae.safetensors
│   ├── config.json
│   ├── transformer/config.json
│   ├── vae/config.json
│   └── text_encoder/
└── separation/
    ├── model_bs_roformer_ep_317_sdr_12.9755.ckpt
    └── model_bs_roformer_ep_317_sdr_12.9755.yaml
```

- **FLUX**　[加载器](../app/services/flux3_klein.py)从根目录的 `model.safetensors` 读取主权重，从 `ae.safetensors` 读取 VAE。还需保留上游配置引用的文本编码器、分词器和调度器所需本地文件。`transformer/` 下只需要配置，文本编码器的分片索引和所有对应权重仍须齐全。
- **翻译与语音**　云盘初检只检查 `config.json`。即使初检通过，缺少权重、索引引用的分片或分词器也会导致拉取或加载失败。
- **文件格式**　使用实际文件，避免 Git LFS 指针、软链接、空文件和额外的目录层级。请通过「拉取磁盘」在 `/content/model_cache` 中创建并校验 SSD 副本。手工复制到该目录的文件缺少校验记录，无法直接入驻内存。

以 [app/config.py](../app/config.py) 中的 `model_specs` 和[传输校验逻辑](../app/workers/disk_transfer.py)为准。模型由各上游项目发布，下载和使用前请阅读对应授权条件。

### 示例下载翻译模型

若尚未准备权重，可在首页 **No.A-2 完成后** 新建一个单元格。以下示例会把 [Hy-MT3-7B 的完整快照](https://huggingface.co/tencent/Hy-MT3-7B/tree/main)下载到 Drive，约 15 GB。确保 Drive 和实例 SSD 分别有足够空间，给环境和输出另留余量。已备好模型可跳过这一步。

```python
from huggingface_hub import snapshot_download

drive_root = Path(os.environ.get("AI_STUDIO_DRIVE_DIR", "/content/drive/MyDrive/AI_Studio"))
if not Path("/content/drive/MyDrive").is_dir():
    raise RuntimeError("请先挂载 Google Drive")
snapshot_download(
    repo_id="tencent/Hy-MT3-7B",
    local_dir=drive_root / "models" / "hy_mt3" / "Hy-MT3-7B",
)
```

[`snapshot_download`](https://huggingface.co/docs/huggingface_hub/en/guides/download) 会保留上游文件层级。等待下载完成后，在网关「总览」刷新状态，再点「拉取磁盘」。使用相同方法准备 Qwen 系列时，同时替换 `repo_id` 和目标目录。MiniMax-H3 上游包含多种变体，按清单选择五个文件即可。

## 显存策略

模型按 **Drive → 实例 SSD → 系统内存 → GPU 显存** 的顺序手动加载。系统内存和显存分别计量。下表按网关探测到的**总显存**选择运行方式，实际加载还会检查剩余容量和已有模型占用。

| 总显存 | FLUX.3 Image Klein | MiniMax-H3 |
| --- | --- | --- |
| 低于 36 GiB，例如 L4 | 受管显存 | 受管显存 |
| 36 GiB 至不足 48 GiB，例如 A100 40 GB | 全量 CUDA 驻留 | 受管显存 |
| 至少 48 GiB，例如 A100 80 GB | 全量 CUDA 驻留 | ComfyUI `--highvram` 全量驻留 |

「受管显存」表示手动激活已经成功，推理时引擎可按需在 CPU 与 GPU 间迁移权重。H3 五件套约 42.9 GiB，需要相应的磁盘与系统内存空间。能选择某种显存模式并不保证任意分辨率、时长和批量都能运行。第一次生成可先用单张 1K 图片或短时 480p 视频。

「退回内存」会解除 GPU 激活，后续推理前须再次点击「加载显存」。如果仅需刷新权重，先等任务结束，退回并卸载内存，删除该模型的 SSD 缓存后再拉取。网关不会删除 Drive 上的模型文件。

## 管理密钥

默认的 `deploy` 在实例私有目录生成 `admin.key`，同一实例再次部署可复用。若文件面板不便查看，在 **No.A-3 成功后** 可将密钥下载到自己的可信设备，避免在笔记本输出中显示明文。

```python
from google.colab import files

if not os.environ.get("API_KEY"):
    files.download("/content/.ai-studio-runtime/admin.key")
```

若想自备密钥，用密码管理器生成至少 32 个可打印的 ASCII 随机字符，避免首尾空格。在 Colab 的 Secrets 中保存为 `API_KEY` 并对当前笔记本授权。启动器会拒绝过短的密钥、控制字符和旧模板值。在 **No.A-2 与 No.A-3 之间** 执行以下代码。部署器直接读取进程环境中的 `API_KEY`，仅写进仓库 `.env` 无法替代这一步。

```python
from google.colab import userdata

os.environ["API_KEY"] = userdata.get("API_KEY").strip()
```

控制台使用浏览器同源 `localStorage` 记住手动填写的密钥。同源标签页共享配置，隧道域名改变后需重新输入。共享设备使用完毕后清空「API Key」并保存。旧链接中的 `api_key` 不会用于登录，控制台会将其从地址栏移除，但服务器或代理可能已记录初始请求。

**更换密钥**　如果用过旧版默认值或公开示例值，或曾把管理密钥放进链接、笔记本输出、截图或日志，请将涉及的密钥视为已泄露。更新每个受影响实例的 Secret，重新执行上面的注入代码和 No.A-3，确认旧服务已停止，再更新控制台和其他客户端。仅清空浏览器或重启网关可能仍会沿用原密钥。任何复用该值的其他服务也需要单独更换密钥。

## 保留任务历史

不设置 `DATABASE_URL` 时，任务写入实例临时目录下的 `tasks.sqlite3`。删除运行时后不能依赖这个文件恢复记录。需要从新实例查看历史任务时，准备一个可从 Colab 访问的 PostgreSQL 17 数据库。

| 配置 | 用途 | 何时提供 |
| --- | --- | --- |
| `DATABASE_URL` | 日常读写任务，建议使用 `gateway_app` 角色 | 启动网关时 |
| `DATABASE_DIRECT_URL` | 使用有建表和授权权限的连接执行 Alembic 迁移 | 初始化或升级表结构时 |

连接串格式见 [.env.example](../.env.example)。两个地址指向同一数据库，使用服务商提供的主机、端口和 TLS 参数。首次迁移前先在数据库中创建能登录的 `gateway_app` 角色。[行级安全策略](../alembic/versions/0002_enable_rls_policies.py)优先使用这个角色，[授权迁移](../alembic/versions/0003_gateway_runtime_grants.py)只对已存在的角色生效。

**首次迁移或升级**　把迁移连接串保存为 Colab Secret `DATABASE_DIRECT_URL`。在 **No.A-2 完成后、启动前** 运行下列单元格，仅向迁移子进程传入该值。迁移已完成的数据库可以跳过此步骤。

```python
from google.colab import userdata

subprocess.run(
    [sys.executable, "-m", "alembic", "upgrade", "head"],
    cwd=root,
    env={**os.environ, "DATABASE_DIRECT_URL": userdata.get("DATABASE_DIRECT_URL")},
    check=True,
)
```

**每个新实例**　将日常连接串保存为 Colab Secret `DATABASE_URL`，授权后在 **No.A-3 之前** 注入。

```python
from google.colab import userdata

os.environ["DATABASE_URL"] = userdata.get("DATABASE_URL").strip()
```

如果部署环境已经提供 `DATABASE_DIRECT_URL`，安装和部署脚本会按各自的配置执行迁移。只传 `DATABASE_URL` 时会跳过自动迁移。部署器也读取以下文件，优先级从高到低为进程环境、仓库 `.env`、`/content/.ai-studio-runtime/database.env`、`/content/drive/MyDrive/AI_Studio/database.env`。避免在可共享的 Drive 目录存放高权限凭据。

`gateway_nodes`、`inference_tasks` 和 `task_timeline_events` 分别记录实例、推理任务和时间线。同步与异步推理都会记录，资源装卸不会写进任务历史。提示词、翻译文本和转写结果可能留在数据库中，请按内容敏感度管理访问权限。

## 文件与实例生命周期

| 内容 | Colab 默认位置 | 重启或释放后的变化 |
| --- | --- | --- |
| 云盘模型 | `/content/drive/MyDrive/AI_Studio/models/` | 新实例重新挂载后可复用 |
| 已校验的 SSD 缓存 | `/content/model_cache/<模型 ID>/` | 同实例重启会检查已有缓存，新实例需重新拉取 |
| 工作目录与默认 SQLite | `/tmp/ai_studio_gateway_tmp/` | 随实例释放，`AI_STUDIO_TMP_DIR` 可覆盖 |
| 图片、视频与分离音轨 | `/content/drive/MyDrive/AI_Studio/outputs/` | 文件可能仍在 Drive，网关只给当前 `boot_id` 下可用的任务签发链接 |
| 网关状态与默认密钥 | `/content/.ai-studio-runtime/` | 默认仅随当前实例存在 |

`AI_STUDIO_DRIVE_DIR` 控制 `models/` 和默认 `outputs/` 的父目录。可以通过 `AI_STUDIO_OUTPUT_DIR` 单独指定输出位置。`AI_STUDIO_LOCAL_CACHE_DIR` 必须在真正的本地磁盘上，不能与 Drive 目录重叠。自定义路径时，在启动前通过 `os.environ` 设置。

媒体流和大段 Base64 不写入任务数据库。重启网关后，历史媒体任务即使状态仍为 `succeeded`，也可能显示 `media_available: false`。请在重启前下载成品。若文件已写入 Drive，可直接检查输出目录。

## 重启与更新

**只检查状态**　同一笔记本执行下面的命令，不会重启网关或更换隧道。首次显示 `Drive=未探测` 时先在「总览」点击「刷新状态」。

```python
subprocess.run([*runtime, "health"], cwd=root, check=True)
```

**同一实例重启**　先确认传输和推理已完成，下载需要的媒体，再运行首页 No.A-3。脚本会停止旧网关及其子进程，生成新的 `boot_id` 和隧道地址。模型需要重新入驻内存并加载显存。

**更新代码**　在首页 No.A-2 的仓库已存在时，运行以下命令，再依次运行 No.A-2 和 No.A-3。`--ff-only` 遇到分支分叉会停止，保留本地修改供检查。

```python
subprocess.run(["git", "pull", "--ff-only", "origin", "main"], cwd=root, check=True)
```

**历史清理前的克隆**　如果提示无法快进，先单独保存并检查自己的改动。使用新目录重新克隆当前 `main`，仅移入已确认不含凭据的改动。不要合并或推回旧分支、标签或 `.git` 目录。在原 Colab 实例中可将 No.A-2 的 `root` 改成空目录路径，例如 `Path("/content/gateway-clean")`，再执行 No.A-2、注入密钥并执行 No.A-3。远程 CLI 脚本仍使用其配置的仓库路径。

**更换或释放实例**　先确认成品已保存。结束使用时通过 Colab「运行时」菜单断开并删除运行时。新实例从 No.A-1 开始，重新挂盘、安装、注入需要的配置并部署。运行时生命周期与 Drive 限制见 [Colab FAQ](https://research.google.com/colaboratory/faq.html)。

## 排查问题

| 现象或错误码 | 建议检查 |
| --- | --- |
| `nvidia-smi` 不存在或 `cuda_available=false` | 核对当前连接的运行时是否已分配 NVIDIA GPU，CPU 或 TPU 无法执行此部署流程 |
| 找不到 `npm` 或提示 `Console dist not built yet` | 运行 `node --version` 和 `npm --version` 检查前端工具链。可使用 Node.js 22 和 npm。安装后从失败的单元格重新开始，确保 No.A-1 已完成挂盘、No.A-2 已完成构建 |
| `deploy` 进程提前退出、隧道超时 | 先看网关日志，再看隧道日志。可在实例中检查 `http://127.0.0.1:8000/api/v1/system/health/ping`，若本地正常再查隧道 |
| `401 unauthorized` | 使用本次部署打印的域名，核对自设密钥或实例密钥。签名过期时用管理密钥重新查询任务 |
| 已挂载 Drive，部分卡片仍显示「云盘未挂载」 | 对应模型缺文件也会显示这条提示。先确认 `/content/drive/MyDrive` 可访问，再查 `GET /api/v1/system/models` 中该模型的 `model_dir` 和 `missing_files`。未准备的模型可以忽略 |
| `Drive=未探测`，或补齐文件后状态没有更新 | 点击「刷新状态」触发后台扫描。扫描结果缓存约 60 秒，等缓存到期后再刷新。若拉取仍报错，检查模型分片索引、文件大小和 Drive 剩余空间 |
| `409 local_disk_not_ready`、`ram_required`、`model_not_in_vram` | 分别对应还需完成「拉取磁盘」「入驻内存」「加载显存」。每次操作等成功后再进入下一级 |
| `409 dependency_not_ready` | ASR 时间戳或字幕还需将 `qwen3_aligner` 加载至显存 |
| `409 ram_insufficient`、`vram_insufficient` | 查看 `required_gb`、`free_gb` 和占用模型，手动释放相应资源。推理阶段显存不足可降低分辨率、时长或批量 |
| 数据库提示表不存在、权限不足 | 核对两个连接串是否指向同一数据库，检查迁移版本、`gateway_app` 的表权限与行级安全策略 |
| 旧任务可以查看，文件无法下载 | 检查 `media_available`、`node_boot_id` 和输出文件。更换实例或重启后的旧媒体无法通过刷新签名恢复 |

在 Colab 文件面板按需查看 `/content/api_server.log`（网关）、`/content/cloudflared.log`（隧道）和 `/content/comfyui.log`（加载 H3 后）。报告问题时附上提交号、GPU 型号、模型 ID、失败步骤与脱敏错误即可。
