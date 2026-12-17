# AI Studio Gateway 文档导航

| 我想做什么 | 从哪里开始 |
| --- | --- |
| 第一次使用自己的 Colab GPU | [部署与第一次推理](../README.md) · [在 Colab 打开示例](https://colab.research.google.com/github/huolongguo-no-chili/Ai_Studio_Gateway/blob/main/doc/colab.ipynb) |
| 准备某个模型的权重、查看显存要求 | [模型文件清单](colab.md#模型文件清单) · [显存策略](colab.md#显存策略) |
| 设置密钥、使用 PostgreSQL 保存历史 | [管理密钥](colab.md#管理密钥) · [保留任务历史](colab.md#保留任务历史) |
| 从程序调用网关、处理任务和下载 | [REST API 调用手册](api.md) |
| 在同一实例更新代码、找日志或排错 | [重启与更新](colab.md#重启与更新) · [排查问题](colab.md#排查问题) |

## 运行结构

浏览器工作台和外部客户端共用 FastAPI。Colab 中网关默认监听 `127.0.0.1:8000`，由 Cloudflare Quick Tunnel 提供临时 HTTPS 入口。网关托管 Vue 构建产物，独立的推理进程只在实例内部使用。

| 组件 | 代码入口 | 负责的工作 |
| --- | --- | --- |
| 环境与进程 | [setup_colab.sh](../scripts/setup_colab.sh) · [colab_runtime.py](../scripts/colab_runtime.py) | 安装依赖、构建控制台、启动网关和隧道、校验启动标识 |
| 控制台 | [frontend/src](../frontend/src/) · [模型表单](../frontend/src/specs/models.ts) | Vue 3、TypeScript、Pinia 和 Vue Router，提供总览、六个工作台与任务队列 |
| 网关 | [main.py](../app/main.py) · [routers](../app/routers/) · [schemas](../app/schemas/) | 路由、鉴权、参数校验和响应格式 |
| 模型缓存 | [config.py](../app/config.py) · [model_cache.py](../app/core/model_cache.py) | 定义权重目录、检查 Drive 文件、校验 SSD 副本 |
| 推理调度 | [vram_manager.py](../app/core/vram_manager.py) · [dispatcher.py](../app/core/dispatcher.py) | 检查设备上的实际驻留状态、资源余量与推理条件 |
| 模型适配 | [services](../app/services/) · [workers](../app/workers/) | H3 使用本机 ComfyUI（`127.0.0.1:8188`），ASR 和 Aligner 共用独立的 Python 3.12 进程 |
| 任务与存储 | [task_manager.py](../app/core/task_manager.py) · [db](../app/db/) · [迁移脚本](../alembic/versions/) | 调度推理、处理取消、记录请求与结果、管理媒体可用状态 |

## 本地开发预览

本地预览适合检查页面和接口。准备已安装网关依赖的 Python 环境（优先使用仓库内的 `.venv`）、Node.js 和 npm。在仓库根目录选择对应平台的启动脚本，它会检查前端源码和依赖，必要时重建 `frontend/dist`。

| 平台 | 启动 | 检查状态 | 结束预览 |
| --- | --- | --- | --- |
| Windows PowerShell | `.\scripts\local_gateway.ps1 start` | `.\scripts\local_gateway.ps1 status` | `.\scripts\local_gateway.ps1 stop` |
| macOS、Linux、Git Bash | `bash scripts/local_gateway.sh start` | `bash scripts/local_gateway.sh status` | `bash scripts/local_gateway.sh stop` |

默认地址为 `http://127.0.0.1:8765/`。未设置 `API_KEY` 时，回环地址的本地密钥存放在用户主目录下的 `.ai-studio-gateway/local.key`。同一脚本还支持 `restart` 和 `logs 50`。完整 GPU 推理仍需相应的权重、CUDA 和模型运行环境。

前端开发时保持本地网关运行，在另一个终端执行 `npm --prefix frontend run dev`。Vite 默认监听 `127.0.0.1:5173`，把 `/api` 代理到本地网关。如更改后端端口，同时设置 `VITE_API_PROXY_TARGET`。构建检查用 `npm --prefix frontend run build`。

## 从本机管理已有 Colab 会话

使用[部署笔记本](colab.ipynb)不需要安装 CLI。若已通过 Google Colab CLI 管理会话，可以使用 [PowerShell 脚本](../scripts/colab_remote.ps1)或 [Bash 脚本](../scripts/colab_remote.sh)。默认会话名为 `gateway`，可通过 `COLAB_SESSION` 指定目标。

| 目的 | Windows PowerShell | macOS、Linux、Git Bash |
| --- | --- | --- |
| 检查现有会话 | `.\scripts\colab_remote.ps1 status` | `bash scripts/colab_remote.sh status` |
| 查看网关状态 | `.\scripts\colab_remote.ps1 health` | `bash scripts/colab_remote.sh health` |
| 查看最近日志 | `.\scripts\colab_remote.ps1 logs 50` | `bash scripts/colab_remote.sh logs 50` |

远程脚本的 `deploy` 会同步 `origin/main` 再重启，`restart` 仅重启。笔记本中的 `colab_runtime.py deploy` 使用当前检出的代码。两种重启方式都会更新公网地址。详见[远程运维说明](../.agents/skills/colab-operator/references/operations.md)。

## 提交前检查

将本地凭据放在仓库外。提交前用 `git diff --cached --name-only` 核对暂存文件，私下审阅差异，并清除笔记本输出。特别留意数据库导出、个人路径、下载链接和云服务标识。`.gitignore` 不能保护已经跟踪或强制添加的文件。

安装 [pre-commit](https://pre-commit.com/) 后，在自己的克隆根目录执行一次 `pre-commit install`。仓库的[提交钩子](../.pre-commit-config.yaml)会对暂存变更运行 [Gitleaks](https://github.com/gitleaks/gitleaks)，在默认检测基础上增加[项目规则](../.gitleaks.toml)。首次运行会准备本地工具环境。已安装 Gitleaks 时也可手动检查。

```bash
gitleaks git --staged --redact --ignore-gitleaks-allow
gitleaks git --log-opts="--all --full-history" --redact --ignore-gitleaks-allow
```

发现真实凭据已公开时，先撤销或更换凭据，再清理历史和旧克隆。请勿把命中内容粘贴到公开 Issue。历史清理和缓存处理见 [GitHub 官方说明](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository)。

## 维护与历史设计

当前协作约定见 [AGENTS.md](../AGENTS.md)。以下文档保留各阶段的设计背景，部分接口、目录和验收结论对应当时的版本。

- [Vue 3 与 PostgreSQL 架构方案](vue3-postgres-architecture-plan.md)记录前端拆分、统一调度与任务表设计。
- [早期验收与整改草案](archive/inference-gateway-remediation-plan.md)记录初版问题与排查依据。
- [推理网关优化方案](archive/inference-gateway-optimization-plan.md)记录缓存、资源管理和临时签名设计。
