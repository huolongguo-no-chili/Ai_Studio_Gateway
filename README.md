# AI Studio Gateway v5.0

面向云端 GPU（Google Colab L4 22GB / A100 40GB+，Cloudflare Tunnel 公网 HTTPS）的 **6 模型独立 REST API 网关与可视化调度工作台**。

## 独立模型接口一览

| 模型 | 独立端点 | 模式 | 输入方式 |
| :--- | :--- | :--- | :--- |
| `Comfy-Org/MiniMax-H3` | `POST /api/v1/minimax-h3/generations` | 异步 | JSON / Multipart / URL / Base64 |
| `black-forest-labs/flux-3-image-klein` | `POST /api/v1/flux3-klein/generations` | 同步 / 异步 | JSON / Multipart / URL / Base64 |
| `tencent/Hy-MT3-7B` | `POST /api/v1/hy-mt3/translations` | 同步 / 异步 | JSON（单条 / 批量） |
| `Qwen/Qwen3-ASR-1.7B` | `POST /api/v1/qwen3-asr/transcriptions` | 同步 / 异步 | JSON / Multipart / URL / Base64 |
| `Qwen/Qwen3-ForcedAligner-0.6B` | `POST /api/v1/qwen3-aligner/alignments` | 同步 / 异步 | JSON / Multipart / URL / Base64 |
| `BS-RoFormer Viperx-1297` | `POST /api/v1/bs-roformer/separations` | 同步 / 异步 | JSON / Multipart / URL / Base64 |

## 系统管理接口

- `GET /api/v1/system/health`：GPU 显存、系统内存（RAM）实时占用、驻留模型与队列状态
- `GET /api/v1/system/models`：6 个模型的元数据、磁盘落盘状态及显存 / 系统内存驻留状态
- `POST /api/v1/system/vram/preload` / `POST /api/v1/system/vram/unload`：手动加载或卸载 GPU 显存驻留模型
- `POST /api/v1/system/ram/preload` / `POST /api/v1/system/ram/unload`：手动将模型入驻系统内存（0 显存占用）或彻底释放系统内存并归还 OS
- `GET /api/v1/tasks` / `GET /api/v1/tasks/{task_id}` / `DELETE /api/v1/tasks/{task_id}`：统一异步任务列表、查询与清理
- `GET /api/v1/files/{filename}`：产物下载（支持 `X-API-Key`、`Authorization: Bearer`、资源专用短期签名 与 HTTP Range）

## Colab 一键启动

### 1. 挂载云盘并初始化环境

```python
from google.colab import drive
drive.mount('/content/drive')

REPO_URL = "https://github.com/你的用户名/你的仓库名.git"
!git clone $REPO_URL /content/gateway
!bash /content/gateway/scripts/setup_colab.sh
```

### 2. 启动网关与 Cloudflare 公网隧道

在 Colab 的运行环境中启动网关。部署器会生成随机管理密钥，首次启动时提示实例私有文件 `/content/.ai-studio-runtime/admin.key` 的位置。使用已有密钥时，设置环境变量 `API_KEY`（至少 32 个字符）。

```python
import subprocess
import sys

subprocess.run([sys.executable, "/content/gateway/scripts/colab_runtime.py", "deploy"], check=True)
```

在控制台顶部输入密钥。同一浏览器的同源标签页共用 `localStorage` 中的密钥，清空输入框可删除它。管理与推理请求通过 `X-API-Key` 或 Bearer 请求头认证。产物链接默认有效两小时，单任务轮询链接有效十五分钟。使用管理密钥刷新任务详情可取得新产物链接。

部署器核对本网关监听端口、本地与公网 `/api/v1/system/health/ping` 返回的同一 `boot_id`，再输出公网地址和当前提交。携带管理密钥访问 `/api/v1/system/ready` 可以查版本和提交。

### 3. 手动加载和传输

从控制台依次执行「拉取到磁盘」「入驻内存」「加载显存」。低于 36 GiB 的 GPU 上，手动激活 FLUX 或 H3 后会显示「受管显存（按需迁移）」。悬停可查看上次探测的 CPU 与 CUDA 权重字节。大显存卡按实际全量驻留验收。开启 ASR 时间戳或生成 SRT/VTT 前，还需手动激活 Aligner。

拉取使用 Colab 已挂载的 Google Drive，全网关最多同时传输四个文件。每个文件顺序读取，每 16 MiB 实时刷新进度，每 256 MiB 或收到停止信号时将断点刷到 SSD。取消保留 `.part` 和 `.part.meta`。进度含可复用字节，本次速率只计新传输的数据。只有完整模型提交 `.manifest.json` 后才允许加载，随后可以离线使用。云盘文件更新时应刷新修改时间，保留同一大小和修改时间的内容变更需要手动清理本地缓存并重新拉取。

4.x 已发布的 SSD 快照在启动时就地升级。旧版未发布的分块在下一次显式拉取时重新传输。浏览器首次使用新版需输入一次管理密钥。原先配置 Drive API 或 rclone 的部署需挂载项目约定的 Drive 目录。

本地预览可使用 `scripts/local_gateway.ps1` 或 `scripts/local_gateway.sh`。启动时优先读取 `API_KEY`，未设置时使用当前用户的私有文件 `~/.ai-studio-gateway/local.key`。历史整改与验收记录已归档至 [doc/README.md](doc/README.md)。
