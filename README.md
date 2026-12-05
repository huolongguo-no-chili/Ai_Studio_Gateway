# AI Studio Cloud Gateway (六合一模型可视化调度台 & REST API)

专为 Google Colab GPU + Google Drive 模型库打造的一站式推理网关与中文可视化测试中心。每次启动只需从本仓库拉取最新代码，点击生成的公网链接即可直接进入可视化控制台，同时支持任意外部 App 通过标准 HTTP 接口调用。

## 已集成模型与接口

| 模块 | 模型 | API 路径 |
| :--- | :--- | :--- |
| 有声视频生成 | `Comfy-Org/MiniMax-H3` (`fl2va` + 4步 Turbo LoRA) | `POST /v1/video/generate` |
| 生图与指令改图 | `black-forest-labs/flux-3-image-klein` (BF16) | `POST /v1/image/generate` |
| 人声与伴奏分离 | `BS-RoFormer Viperx-1297` | `POST /v1/audio/separate` |
| 语音转写与时间轴 | `Qwen3-ASR-1.7B` + `Qwen3-ForcedAligner-0.6B` | `POST /v1/audio/transcribe` |
| 多语种工业精翻 | `tencent/Hy-MT3-7B` | `POST /v1/text/translate` |
| 异步进度查询 | 通用任务状态轮询 | `GET /v1/tasks/{task_id}` |

## Colab 极简启动模板 (`02_Model_API_Server.ipynb`)

### 代码块 1：挂载云盘与拉取仓库初始化
```python
from google.colab import drive
drive.mount('/content/drive')

REPO_URL = "https://github.com/你的用户名/你的仓库名.git"
!rm -rf /content/gateway && git clone $REPO_URL /content/gateway
!bash /content/gateway/scripts/setup_colab.sh
```

### 代码块 2：一键启动公网可视化控制台与 API 服务
```python
import os, re, time, subprocess, requests
from google.colab import userdata

try:
    api_key = userdata.get("MY_API_KEY").strip()
except Exception:
    api_key = "sk-studio-8888"

!pkill -f "uvicorn server:app" || true
!pkill -f "/content/cloudflared" || true

env = os.environ.copy()
env["API_KEY"] = api_key
api_log = open("/content/api_server.log", "w")
api_proc = subprocess.Popen(
    ["uvicorn", "server:app", "--host", "127.0.0.1", "--port", "8000"],
    cwd="/content/gateway", env=env, stdout=api_log, stderr=subprocess.STDOUT
)

for _ in range(30):
    try:
        if requests.get("http://127.0.0.1:8000/v1/health", timeout=1).status_code == 200:
            break
    except Exception:
        time.sleep(1)

cf_log = open("/content/cloudflared.log", "w")
subprocess.Popen(["/content/cloudflared", "tunnel", "--url", "http://127.0.0.1:8000"], stdout=cf_log, stderr=subprocess.STDOUT)

pub_url = None
for _ in range(30):
    time.sleep(1)
    m = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", open("/content/cloudflared.log").read())
    if m:
        pub_url = m.group(0)
        break

print("=" * 70)
print(f"👉 点击直接进入可视化控制台（已自动免密登录）：\n{pub_url}/?key={api_key}")
print(f"\n🔌 外部 App 调用根地址：{pub_url}")
print(f"🔑 鉴权 Header       ：X-API-Key: {api_key}")
print("=" * 70)

with open("/content/api_server.log", "r") as lf:
    while api_proc.poll() is None:
        line = lf.readline()
        if line:
            print(line, end="", flush=True)
        else:
            time.sleep(2)
```
