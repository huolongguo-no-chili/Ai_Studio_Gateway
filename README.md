# AI Studio Gateway · Google Colab 多模型推理网关

**在自己的 Google Colab GPU 会话里运行六个模型。** 从 Google Drive 加载权重，在浏览器工作台生成视频和图片、翻译文本、转写语音或分离音轨。也可以通过 REST API 提交任务、查询进度和下载结果。管理密钥由自己的网关生成，无需申请 Gemini API 密钥。

**[在 Google Colab 打开部署笔记本](https://colab.research.google.com/github/huolongguo-no-chili/Ai_Studio_Gateway/blob/main/doc/colab.ipynb)** · [模型文件清单](doc/colab.md#模型文件清单) · [REST API 示例](doc/api.md) · [故障排查](doc/colab.md#排查问题) · [开发与文档导航](doc/README.md)

## 可以运行哪些模型

| 用途 | 模型 | 调度 ID | 推理接口（POST） | REST 默认 |
| --- | --- | --- | --- | --- |
| 文生视频、首尾帧控制、音视频生成 | MiniMax-H3 | `minimax_h3` | `/api/v1/minimax-h3/generations` | 异步 |
| 文生图、多参考图编辑 | FLUX.3 Image Klein | `flux3_klein` | `/api/v1/flux3-klein/generations` | 异步 |
| 单条或批量翻译、术语表、保留字幕时间码 | Hy-MT3-7B | `hy_mt3` | `/api/v1/hy-mt3/translations` | 同步 |
| 语音转文字、生成字幕 | Qwen3-ASR-1.7B | `qwen3_asr` | `/api/v1/qwen3-asr/transcriptions` | 同步 |
| 将已知台词或歌词与音频对齐 | Qwen3-ForcedAligner-0.6B | `qwen3_aligner` | `/api/v1/qwen3-aligner/alignments` | 同步 |
| 分离人声与伴奏 | BS-RoFormer Viperx-1297 | `bs_roformer` | `/api/v1/bs-roformer/separations` | 异步 |

六个接口都支持 `sync: true` 和 `sync: false`。控制台默认异步提交，长任务可以在「任务队列」查看详情或请求停止。**只需要准备想用的模型**。例如，普通转写只需 ASR，带时间戳或导出 SRT/VTT 还要加载 Aligner。

## 在 Google Colab 部署

> [!IMPORTANT]
> 部署脚本会通过 Cloudflare Quick Tunnel 创建临时公网地址，适合个人交互式实验。如果你使用免费托管运行时且计算单元余额为零，Google 不允许绕过笔记本、主要通过 Web 界面交互。请先确认账号和使用方式符合 [Colab 使用限制](https://research.google.com/colaboratory/faq.html)。GPU 型号和会话时长取决于当次分配，[临时隧道](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)也不保证持续可用。

### 开始前

- **运行环境**　在 Colab 的「运行时 / 修改运行时类型」中选择 NVIDIA GPU。先检查可用的系统内存、显存和本地磁盘空间，尤其是视频生成场景。参见[显存策略](doc/colab.md#显存策略)。
- **模型权重**　仓库只包含网关代码。按[文件清单](doc/colab.md#模型文件清单)把权重放进「我的云端硬盘」下的 `AI_Studio/models/`。还没有权重时也能先启动控制台，检查连接。
- **任务记录**　首次体验可以不配置数据库，默认使用实例内的 SQLite。需要跨实例保留任务历史时，按[PostgreSQL 指南](doc/colab.md#保留任务历史)提前建表并配置 `DATABASE_URL`。

[示例笔记本](doc/colab.ipynb)包含下面三个代码单元。也可以在 [Colab](https://colab.research.google.com/) 新建笔记本，按顺序复制运行。挂载 Drive 会让运行时内的代码访问云盘文件，请先检查要执行的代码。

### No.A-1　检查 GPU 并挂载云盘

```python
import os
import subprocess
import sys
from pathlib import Path
from google.colab import drive

subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv"], check=True)
subprocess.run(["free", "-h"], check=True)
subprocess.run(["df", "-h", "/content"], check=True)
subprocess.run(["npm", "--version"], check=True)
drive.mount("/content/drive")
```

### No.A-2　获取公开仓库并安装依赖

```python
repo = "https://github.com/huolongguo-no-chili/Ai_Studio_Gateway.git"
root = Path("/content/gateway")
if not (root / ".git").is_dir():
    subprocess.run(["git", "clone", repo, str(root)], check=True)
subprocess.run(["bash", "scripts/setup_colab.sh"], cwd=root, check=True)
```

公开仓库可直接通过 HTTPS 克隆，无需 GitHub 令牌。[安装脚本](scripts/setup_colab.sh)准备主环境、固定版本的 ComfyUI、独立的 Python 3.12 语音环境、Vue 3 控制台和 `cloudflared`。看见「环境初始化完成」后再继续。已有仓库时沿用当前检出版本，更新方法见[重启与更新](doc/colab.md#重启与更新)。

### No.A-3　启动网关并验证连接

```python
runtime = [sys.executable, "scripts/colab_runtime.py"]
subprocess.run([*runtime, "deploy"], cwd=root, check=True)
subprocess.run([*runtime, "health"], cwd=root, check=True)
```

[部署脚本](scripts/colab_runtime.py)核对本地监听端口和隧道两端的 `boot_id`。成功后会输出一个以 `.trycloudflare.com` 结尾的 HTTPS 地址、实例标识和 Git 提交号。检查健康信息中的 `cuda_available` 为 `true`，确认 `gpu_name` 与第一步一致。

1. 打开本次输出的控制台地址，点击顶部「API Key」或「需配密钥」。从同一地址打开时「网关地址」留空。
2. 默认密钥由网关随机生成，保存在实例的 `/content/.ai-studio-runtime/admin.key`。在 Colab 文件面板显示隐藏文件，私下查看或下载该文件，粘贴密钥并点击「保存连接」。也可以在启动前[指定自己的密钥](doc/colab.md#管理密钥)。
3. 在「总览」点击「刷新状态」。能看到实际 GPU 型号、显存和系统内存用量，说明控制台已连接。首次扫描 Drive 需要一些时间。

> [!CAUTION]
> **请只在「连接与密钥」中填入管理密钥。** 持有者可操作所有模型、读取任务和删除记录。请勿在 URL、公开笔记本、截图或 Issue 中粘贴密钥、数据库连接串、带签名的下载链接或未经检查的日志。曾使用旧版默认值、示例值或分享过含密钥的链接时，请先[更换密钥](doc/colab.md#管理密钥)。

旧副本无法快进更新时，请按[更新步骤](doc/colab.md#重启与更新)重新克隆。向公开仓库贡献前请阅读[提交前检查](doc/README.md#提交前检查)。

## 完成第一次推理

以翻译为例，先[准备 Hy-MT3-7B](doc/colab.md#示例下载翻译模型)，然后在「总览」找到对应的模型卡片。按顺序点击下面三个按钮，每一步都等状态更新后再继续。

| 点击 | 数据去向 | 完成标志 |
| --- | --- | --- |
| 拉取磁盘 | 从 Google Drive 并发复制到实例 SSD，校验文件和分片 | 已落盘 |
| 入驻内存 | 从 SSD 读取权重到系统内存 | 已在内存 |
| 加载显存 | 在 GPU 上激活模型 | 显存就绪或受管显存 |

点击「打开工作台」，输入 `The meeting starts at nine.`，目标语言选中文，点击「开始翻译」。看到译文后，在「任务队列 → 详情」可查请求参数、时间线和结果。程序调用示例见[提交翻译并轮询结果](doc/api.md#提交翻译并轮询结果)。

- **切换模型**　容量允许时可以同时保留多个模型。网关不会自动加载或卸载模型。资源不足时对空闲模型依次执行「退回内存」「卸载内存」，需要腾出 SSD 时再悬停「已落盘」并点击「删除缓存」。云盘源文件会保留。
- **停止任务**　排队中或运行中的推理可以请求停止。磁盘传输、内存和显存装卸期间按钮锁定，请等待完成。
- **结束会话**　先下载要保留的图片、视频和音轨，再释放 Colab 运行时。即使使用 PostgreSQL，网关也只为本次启动生成的媒体提供预览和下载。重启会更换 `boot_id`，旧任务的媒体链接随之失效。

## 继续阅读

- [Colab 部署手册](doc/colab.md)涵盖权重来源、精确目录、显存策略、数据库迁移、运行日志和常见错误。
- [API 调用手册](doc/api.md)包含鉴权、模型装卸、异步任务、文件上传下载和安全重试示例。
- [开发与文档导航](doc/README.md)提供本地预览、项目结构、远程运维入口和历史设计记录。
