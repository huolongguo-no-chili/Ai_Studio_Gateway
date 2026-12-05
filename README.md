# AI Studio Gateway v3.0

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
- `GET /api/v1/files/{filename}`：产物下载（支持 `X-API-Key`、`Authorization: Bearer`、`?api_key=` 与 HTTP Range）

## Colab 一键启动

### 1. 挂载云盘并初始化环境

```python
from google.colab import drive
drive.mount('/content/drive')

REPO_URL = "https://github.com/你的用户名/你的仓库名.git"
!rm -rf /content/gateway && git clone $REPO_URL /content/gateway
!bash /content/gateway/scripts/setup_colab.sh
```

### 2. 启动网关与 Cloudflare 公网隧道

```python
import os, re, time, subprocess, requests
from google.colab import userdata

try:
    api_key = userdata.get("MY_API_KEY").strip()
except Exception:
    api_key = "sk-studio-8888"

!pkill -f "uvicorn app.main:app" || true
!pkill -f "/content/cloudflared" || true

env = os.environ.copy()
env["API_KEY"] = api_key
api_log = open("/content/api_server.log", "w")
api_proc = subprocess.Popen(
    ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
    cwd="/content/gateway", env=env, stdout=api_log, stderr=subprocess.STDOUT,
)

for _ in range(30):
    try:
        if requests.get("http://127.0.0.1:8000/api/v1/system/health", timeout=1).status_code == 200:
            break
    except Exception:
        time.sleep(1)

cf_log = open("/content/cloudflared.log", "w")
subprocess.Popen(
    ["/content/cloudflared", "tunnel", "--url", "http://127.0.0.1:8000"],
    stdout=cf_log, stderr=subprocess.STDOUT,
)

pub_url = None
for _ in range(30):
    time.sleep(1)
    m = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", open("/content/cloudflared.log").read())
    if m:
        pub_url = m.group(0)
        break

print(f"Console : {pub_url}/?key={api_key}")
print(f"API Base: {pub_url}")
print(f"OpenAPI : {pub_url}/docs")
```
