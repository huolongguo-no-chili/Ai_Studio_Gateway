# AI Studio Gateway v4.0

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

在 Colab 私密数据中设置随机的 `MY_API_KEY`，长度至少 32 字符。控制台通过顶部密钥输入框建立同源会话。REST 管理请求使用 `X-API-Key` 或 Bearer 请求头。产物签名最长 2 小时，任务轮询签名最长 15 分钟，刷新已认证的任务详情可取得新产物链接。

```python
import os
import subprocess
import sys
from google.colab import userdata

env = {**os.environ, "API_KEY": userdata.get("MY_API_KEY"), "REMOTE_PORT": "8000"}
subprocess.run([sys.executable, "/content/gateway/scripts/colab_runtime.py", "deploy"], env=env, check=True)
```

CLI 部署未传入密钥时会生成随机密钥，保存在实例私有的 /content/.ai-studio-runtime/admin.key。部署器核对本地与公网返回的启动标识和 Git 提交后打印控制台地址。再次部署时根据启动代次回收本实例的进程。旧版未登记的服务需要由其原操作者停止。

### 3. 手动加载和传输

从控制台依次执行「拉取到磁盘」「入驻内存」「加载显存」。纯 CPU 或混合卸载状态会显示实际组件分布。开启 ASR 时间戳及 SRT/VTT 还需要单独激活 Aligner。

默认从已挂载的 Drive 读取。配置 `AI_STUDIO_DRIVE_FOLDER_IDS`（模型 ID 到 Drive 文件夹 ID 的 JSON 映射）后，传输进程可使用具有只读 Drive scope 的 Google ADC 和 `google-auth`，按 Range 下载并核对版本。已有 rclone 配置的环境可以通过 `AI_STUDIO_RCLONE_REMOTES` 指定模型到远端目录的映射。两者均未配置时使用 FUSE。磁盘取消保留已验证的分块，显式清理只作用于 SSD。GPU 验收矩阵见 [整改与验收方案](doc/inference-gateway-remediation-plan.md)。

本地回环预览使用 `scripts/local_gateway.ps1` 或 `scripts/local_gateway.sh`。启动时优先读取 `API_KEY`，未设置时生成当前用户私有的 `~/.ai-studio-gateway/local.key`。首次在控制台顶部输入该文件中的密钥即可。


### 传输与验收

设置多个来源时，传输器按 Drive API、rclone、FUSE 的顺序选择每个模型的来源。生成分块与任务账本需要可写的本地 SSD。默认断点块为 32 MiB，全网关最多 4 个传输流，预留 10 GiB 磁盘余量。可选的 Drive API 后端需要 google-auth 和具有 Drive 只读 scope 的应用默认凭据。rclone 后端需要已配置且支持文件摘要的 remote。两种后端的映射值都指向该模型的实际权重子目录。

FUSE 可通过 `AI_STUDIO_SOURCE_MANIFESTS` 指定模型 ID 到可信本地发布清单绝对路径的 JSON 映射。清单格式见下例，摘要由发布者通过可信渠道提供。未配置时，传输器在本次拉取中读取源文件生成独立摘要，再校验 SSD 成品。同名同大小的变更会重新校验。断点与 SQLite 账本只能在同一块本地磁盘上恢复。

```json
{"format":1,"model":"hy_mt3","files":{"config.json":{"size":123,"sha256":"<64 位小写 SHA-256 十六进制值>"}}}
```

示例只展示格式，实际清单须列全该模型文件。各卡型性能、驻留循环和输出质量的实测判据见 [验收清单](doc/inference-gateway-remediation-plan.md#7-云端实机验收清单)。
