# AI Studio Gateway v5.0

面向云端 GPU（Google Colab L4 22GB / A100 40GB+，Cloudflare Tunnel 公网 HTTPS）的 **6 模型独立 REST API 网关、Vue 3 锁定视口控制台与海外 PostgreSQL 规范化任务账本平台**。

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
- `POST /api/v1/system/disk/sync` / `POST /api/v1/system/disk/clear`：将模型从 Google Drive 并发拉取至本地高速 SSD（拉取期间锁定直至完成），或在卸下内存后手动清理本地 SSD 缓存
- `POST /api/v1/system/vram/preload` / `POST /api/v1/system/vram/unload`：手动加载或卸载 GPU 显存驻留模型
- `POST /api/v1/system/ram/preload` / `POST /api/v1/system/ram/unload`：手动将模型入驻系统内存（0 显存占用）或彻底释放系统内存并归还 OS
- `GET /api/v1/tasks` / `GET /api/v1/tasks/{task_id}` / `POST /api/v1/tasks/{task_id}/cancel` / `DELETE /api/v1/tasks/{task_id}`：基于海外 PostgreSQL 17 的全量同步/异步推理任务筛选分页、详情审计、运行中断与清理（图像/音视频非结构化产物不入库，当前实例有效期内及时下载）
- `GET /api/v1/files/{filename}`：当前会话临时媒体产物下载（支持 `X-API-Key`、`Authorization: Bearer`、资源专用短期签名 与 HTTP Range）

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

从控制台依次执行「拉取磁盘」「入驻内存」「加载显存」。拉取进行中胶囊原位展示渐变进度并锁定（禁止中途取消）；落盘完成后呈现绿色「已落盘」，未驻留内存/显存时鼠标悬停变红即可一键清理本地 SSD 缓存。低于 36 GiB 的 GPU 上，手动激活 FLUX 或 H3 后显示「受管显存」。开启 ASR 时间戳或生成 SRT/VTT 前，还需手动激活 Aligner。

配置环境变量 `DATABASE_URL`（及可选 `DATABASE_DIRECT_URL`，参考 `.env.example`）后，网关自动将全部 6 个模型的同步与异步推理任务持久化至海外 PostgreSQL 17 数据库（Alembic 迁移：`alembic upgrade head`）。生成的视频、图像与分离音轨等非结构化二进制媒体绝不写入数据库，请在生成当次算力会话内及时下载。

本地预览可使用 `scripts/local_gateway.ps1` 或 `scripts/local_gateway.sh`（自动构建 `frontend/dist` 并后台启动 FastAPI）。前端独立开发可运行 `npm --prefix frontend run dev`（自动代理 `/api` 至 `127.0.0.1:8765`）。架构设计与历史归档详见 [doc/README.md](doc/README.md)。
