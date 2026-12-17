# REST API 调用手册

[返回首页](../README.md) · [准备模型](colab.md#模型文件清单) · [资源装卸](#资源装卸) · [翻译示例](#提交翻译并轮询结果) · [媒体示例](#上传音频并获取转写) · [任务与下载](#管理任务和下载文件)

网关启动后，`/docs` 提供接口浏览，`/openapi.json` 提供 OpenAPI 描述。每个模型工作台也有对应的 API 文档。以下示例使用 Python 和 `requests`，所有接口路径均以 `/api/v1` 为前缀。

## 连接网关

在刚部署好的 Colab 笔记本中运行以下代码。它通过实例回环地址连接网关，不需要复制密钥或把密钥打印出来。

```python
import os
import time
import uuid
from pathlib import Path
import requests

base = "http://127.0.0.1:" + os.getenv("REMOTE_PORT", "8000")
key = os.getenv("API_KEY") or Path("/content/.ai-studio-runtime/admin.key").read_text().strip()

def api(method, path, *, request_id=None, **kwargs):
    headers = {"X-API-Key": key}
    if request_id:
        headers["Idempotency-Key"] = request_id
    response = requests.request(
        method, base + "/api/v1" + path, headers=headers,
        timeout=(5, 60), allow_redirects=False, **kwargs,
    )
    if response.status_code >= 400:
        raise RuntimeError(response.status_code, response.text[:500])
    return response.json()

print(api("GET", "/system/ready"))
```

从自己的电脑调用时，把上面的 `base` 和 `key` 两行替换为下面的配置。将本次部署的 HTTPS 地址（不含 `/api/v1`）和管理密钥分别放入客户端环境变量。只向自己的网关发送管理密钥。

```python
base = os.environ["GATEWAY_URL"].rstrip("/")
key = os.environ["API_KEY"]
```

| 请求 | 用途 |
| --- | --- |
| `GET /api/v1/system/health/ping` | 免鉴权，返回 `status` 与 `boot_id`，可用于比对本地和公网实例 |
| `GET /api/v1/system/ready` | 返回 `version`、`commit`、`boot_id` 与 `status` |
| `GET /api/v1/system/health` | 查看可用显存与内存、`ram_models`、`vram_models`、装卸进度和队列长度 |
| `GET /api/v1/system/models?refresh=true` | 请求后台扫描 Drive，查看各模型的 `missing_files`、`local_disk_ready`、`in_ram`、`in_vram` 和 `device_detail` |

管理与推理请求接受 `X-API-Key` 或 `Authorization: Bearer <密钥>`。任务详情与文件也支持有时限的只读签名。配置错误可先检查 HTTP 状态和响应中的 `error.code`、`error.message`、`error.details`。

工作台的 cURL、Python 和 TypeScript 示例均从客户端环境读取 `GATEWAY_URL` 和 `API_KEY`，使用公开样本和默认参数。音频示例读取当前目录的 `sample.wav`，对齐时请同时替换为对应台词。请在可信终端或服务端进程中运行，避免把管理密钥打包进浏览器应用。不要将密钥拼进请求或页面 URL，也不要向重定向目标转发鉴权头。

## 资源装卸

已在控制台加载模型的读者可直接跳到[翻译示例](#提交翻译并轮询结果)。否则，先从[首页表格](../README.md#可以运行哪些模型)取下划线形式的调度 ID，作为请求体中的 `model`。这里以 `hy_mt3` 为例。

```python
def model_state(model):
    items = api("GET", "/system/models")["models"]
    return next(item for item in items if item["id"] == model)

model = "hy_mt3"
state = model_state(model)
print(state["local_disk_ready"], state["in_ram"], state["in_vram"])
```

逐行选择下表中**尚未完成**的步骤。每一步的请求方法都是 `POST`。收到 `202` 表示操作已受理，等对应状态满足再执行下一步。

| 操作 | 路径 | JSON 请求体 | 用 `model_state(model)` 确认 |
| --- | --- | --- | --- |
| 拉取磁盘 | `/api/v1/system/disk/sync` | `{"model":"hy_mt3"}` | `local_disk_ready` 为 `true` |
| 入驻内存 | `/api/v1/system/ram/preload` | `{"model":"hy_mt3","async_mode":true}` | `in_ram` 为 `true` |
| 加载显存 | `/api/v1/system/vram/preload` | `{"model":"hy_mt3","async_mode":true}` | `in_vram` 为 `true` |
| 退回内存 | `/api/v1/system/vram/unload` | `{"model":"hy_mt3","keep_in_ram":true,"async_mode":true}` | `in_ram` 为 `true` |
| 卸载内存 | `/api/v1/system/ram/unload` | `{"model":"hy_mt3","async_mode":true}` | `in_ram`、`in_vram` 均为 `false` |
| 清除 SSD 缓存 | `/api/v1/system/disk/clear` | `{"model":"hy_mt3"}` | `local_disk_ready` 为 `false` |

例如，下面两行只发起一次磁盘拉取。已落盘时无需重拉。

```python
accepted = api("POST", "/system/disk/sync", json={"model": model})
print(accepted["sync"]["op_id"])
```

通过 `api("GET", "/system/health")` 每隔约 2 秒检查一次。磁盘操作看 `disk_ops[model]`，内存与显存操作看 `resource_op`。核对 `op_id`、`status` 和 `progress_pct`。如果 `status` 为 `failed`，先看 `error` 再决定是否重试。首次扫描可能先返回 `drive_checked=false`，稍后再次读取模型列表。

磁盘拉取固定为异步且不能手动取消。内存、显存装卸使用 `async_mode`，推理接口使用 `sync`。卸载和清缓存时请显式传入 `model`，省略可能影响所有模型。

## 提交翻译并轮询结果

确认 `model_state("hy_mt3")["in_vram"]` 为 `True` 后运行。下面的轮询函数也适用于其他五个模型。等待超时只结束客户端轮询，仍可用任务 ID 查询。

```python
def wait_for_task(task_id, timeout=1800):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        task = api("GET", f"/tasks/{task_id}")
        if task["status"] == "succeeded":
            return task["result"]
        if task["status"] in ("failed", "cancelled"):
            raise RuntimeError(task["status"], task.get("error"))
        time.sleep(2)
    raise TimeoutError(task_id)

request_id = uuid.uuid4().hex
payload = {
    "text": "The meeting starts at nine.",
    "target_lang": "Chinese",
    "format_type": "plain",
    "sync": False,
}
job = api("POST", "/hy-mt3/translations", json=payload, request_id=request_id)
print(job["task_id"], job["status"])
result = wait_for_task(job["task_id"])
print(result["translated_text"])
```

- **异步调用**　`sync: false` 返回 HTTP `202` 和任务对象，包含 `task_id`、`status` 和 `poll_url`。排队和运行状态为 `queued`、`running`。最终状态为 `succeeded`、`failed` 或 `cancelled`。
- **同步调用**　`sync: true` 等待推理并直接返回结果，通常为 HTTP `200`。处理长视频、大批量翻译或经过公网隧道时建议用异步，减少单次请求等待时间。
- **批量与格式**　用 `texts` 数组替换 `text` 可一次提交最多 200 条，按顺序读取 `translations`。`format_type` 支持 `plain`、`srt`、`json`、`html`、`markdown`，可额外提供 `glossary` 术语字典和 `context` 背景信息。
- **网络中断后重试**　保留第一次生成的 `request_id`，用 `api("GET", "/tasks/by-key", request_id=request_id)` 查找已提交的任务。若尚无记录，使用原键和原请求体重试。相同键配不同输入会返回 `409 idempotency_conflict`。新任务再生成新键。

## 上传音频并获取转写

先加载 `qwen3_asr`，将要转写的文件放到客户端的 `speech.wav`，或把路径改为自己的文件。以下示例复用前面的 `api` 和 `wait_for_task`。

```python
with open("speech.wav", "rb") as audio:
    job = api(
        "POST", "/qwen3-asr/transcriptions",
        files={"file": ("speech.wav", audio, "audio/wav")},
        data={"language": "auto", "response_format": "json", "sync": "false"},
    )
result = wait_for_task(job["task_id"])
print(result["text"])
```

想要时间戳时，同时加载 `qwen3_aligner`，在表单里增加 `"with_timestamps": "true"`。选择 `"response_format": "srt"` 或 `"vtt"` 也需要 Aligner。异步任务从结果中读取 `srt` 或 `vtt` 字段。同步返回纯文本或字幕时，直接读取 HTTP 响应的 `.text`，本文的 `api` 函数用于 JSON 响应。

### 其他模型的请求字段

下面四个例子均使用异步模式。视频和图片可以直接将 JSON 请求体传给 `api` 的 `json` 参数。对齐和分离可以复用上面的文件上传方式，替换路径与 `data`。

| POST 路径 | 示例输入 | 成功后从 `result` 读取 |
| --- | --- | --- |
| `/api/v1/minimax-h3/generations` | `{"prompt":"海浪轻拍礁石，远处有海鸥声","resolution":"480p","duration_sec":3,"sync":false}` | `filename`、`url` |
| `/api/v1/flux3-klein/generations` | `{"prompt":"窗边一盆薄荷，晨光，水彩画","resolution":"1K","aspect_ratio":"1:1","sync":false}` | `images[0].filename`、`images[0].url` |
| `/api/v1/qwen3-aligner/alignments` | 上传 `file`，表单填 `{"text":"早上好","language":"Chinese","sync":"false"}` | `alignments`、`segments`、`srt`、`vtt` |
| `/api/v1/bs-roformer/separations` | 上传 `file`，表单填 `{"output_format":"wav","sync":"false"}` | `stems` 数组内各轨的 `stem`、`filename`、`url` |

独立对齐使用音频对应的原文，无需重新识别。语言字段严格使用 [11 种语言的英文枚举](../app/schemas/qwen3_aligner.py)。例如普通话用 `Chinese`，粤语用 `Cantonese`。

除翻译使用 JSON 外，其他模型均支持 JSON 和 `multipart/form-data`。JSON 中的媒体可用可访问的 HTTP(S) 直链、Base64 或 Data URI。返回 HTML 的分享页不能用作媒体直链。

| 模型 | JSON 媒体字段 | 表单文件字段 |
| --- | --- | --- |
| MiniMax-H3 | `first_frame`、`last_frame` | `first_frame_file`、`last_frame_file` |
| FLUX.3 | `reference_images` 数组 | 可重复的 `reference_files`，合计最多 10 张 |
| ASR、Aligner、BS-RoFormer | `audio`、`audio_url` 或 `audio_base64` | `file` 或 `audio_file` |

网关默认单个媒体上限为 512 MiB（`MAX_UPLOAD_MB`），代理也可能限制请求体。远程下载超时由 `DOWNLOAD_TIMEOUT_SEC` 控制，默认 120 秒。

## 管理任务和下载文件

| 请求 | 用途 |
| --- | --- |
| `GET /api/v1/tasks?model=hy_mt3&mode=async&page=1&page_size=20` | 按模型、`mode` 和 `status` 筛选，读取 `items`、`total`。页码从 1 开始，每页最多 100 条 |
| `GET /api/v1/tasks?active=true` | 列出活跃任务 |
| `GET /api/v1/tasks/by-key` | 携带提交时的 `Idempotency-Key` 查任务 |
| `GET /api/v1/tasks/{task_id}` | 查看进度、时间线、错误及结果，媒体任务还需检查 `media_available` |
| `POST /api/v1/tasks/{task_id}/cancel` | 请求停止排队中或运行中的推理，继续查询直至终态 |
| `DELETE /api/v1/tasks/{task_id}` | 删除终态记录，默认保留文件。加 `?delete_files=true` 会同时尝试删除对应输出文件 |
| `GET /api/v1/files/{filename}` | 下载当前实例生成的媒体，支持 HTTP Range。可用 `HEAD` 检查文件响应头 |

下载时优先使用任务结果里的签名 URL。持有链接的人可以在有效期内读取对应资源，请勿公开分享。单任务轮询链接最长 15 分钟，文件链接最长 2 小时。通过签名轮询链接获取的文件链接也受该轮询链接的剩余时间限制。签名过期时，用管理密钥重新请求任务详情即可取得新链接，前提是仍处于本次网关会话且文件可用。

例如，下面的代码将已成功的视频任务保存到客户端当前目录。`job` 应为该次 H3 提交返回的任务对象。`"xb"` 避免覆盖已有文件。

```python
task = api("GET", f"/tasks/{job['task_id']}")
if task["model"] != "minimax_h3" or not task["media_available"]:
    raise RuntimeError("请选择当前会话中已完成且视频可用的 H3 任务")
video = task["result"]
with requests.get(video["url"], stream=True, timeout=(5, 120)) as response:
    response.raise_for_status()
    with open(Path(video["filename"]).name, "xb") as output:
        for chunk in response.iter_content(1024 * 1024):
            output.write(chunk)
```

如果在 Colab 内执行，文件会保存到运行时的工作目录。请在释放实例前将文件下载到自己的设备。更多错误码见[部署排查表](colab.md#排查问题)。
