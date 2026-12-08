# AI Studio Gateway 前后端分离（Vue 3）与 PostgreSQL 数据规范化方案

> **目标定位**：将现有单文件 4200+ 行原生 JS 前端与本地临时 SQLite 架构，升级为 **Vue 3 + TypeScript + Vite 独立前端工程** 与 **海外托管 PostgreSQL（Supabase / Neon 免费层）结构化持久层**，实现前后端彻底解耦、全量推理任务永久规范留存、非结构化媒体零入库。

---

## 1. 开源方案调研对比与技术选型

参照 GitHub 活跃维护的全栈开源实践（`tiangolo/full-stack-fastapi-template`、`create-vue` 官方工程规范），结合本网关「海外 Colab 临时 GPU 节点 + 多线程串行引擎调度」特性，选型对比如下：

| 模块层 | 备选方案对比 | 最终选定方案 | 选型理由（依赖、性能与 IDE 友好度） |
| :--- | :--- | :--- | :--- |
| **海外免费 PostgreSQL** | **Supabase Free**（美东 `us-east-1`，500 MB 存储，自带 Supavisor 连接池） vs **Neon Free**（美东 `us-east-1`，512 MB 存储，Scale-to-Zero） | **标准 PG 16/17 协议（同时兼容 Supabase 与 Neon 免费层）** | 均与 Colab 北美机房同区（延迟 5~20ms）；仅存结构化任务文本与 JSONB 元数据，500 MB 免费额度可容纳 **30 万+ 条**任务记录。 |
| **Python ORM 与 PG 驱动** | `SQLAlchemy 2.0 + asyncpg` vs **`SQLAlchemy 2.0 + psycopg[binary] (v3) + Alembic`** | **`SQLAlchemy 2.0` + `psycopg[binary]>=3.2` + `Alembic`** | 现有 GPU 调度工作线程运行于 `ThreadPoolExecutor`；Psycopg v3 是官方现代双模驱动，既避免跨 `asyncio` 事件循环死锁，又通过 `prepare_threshold=None` 原生兼容云端 PgBouncer/Supavisor 连接池；`Mapped[T]` 泛型注解在 IDE 中拥有完整静态类型提示。 |
| **前端工程底座** | Vue 3 裸写 JS vs **`Vue 3.5 (<script setup>) + TypeScript + Vite 6 + Pinia + Vue Router 4`** | **`create-vue` 标准 TS 架构（不绑重型 UI 组件库）** | 组件化拆分彻底告别 4200 行单文件维护噩梦；不引入 Element/AntD 等重样式冲突库，100% 原生继承项目既定 Gemini / Material 3 蓝白灰 CSS 设计令牌，Volar/vue-tsc 提供端到端类型校验。 |
| **前后端契约对齐** | 手写散装 `fetch` vs **统一 Typed HTTP Client（基于 FastAPI OpenAPI Schema）** | **集中式 `src/api/` 类型化服务层** | 统一注入 `X-API-Key`、动态切换算力节点 Base URL、统一处理 `401 / 409` 结构化错误码与幂等键。 |

---

## 2. 核心业务与数据边界铁律

1. **只记 AI 推理任务，不记资源运维流水**：
   - 「拉取到磁盘 / 入驻内存 / 加载显存 / 退回内存 / 卸载内存」等硬件调度动作仅在内存实时透出进度，**不写入 PostgreSQL**，保持数据库纯粹干净。
   - 全部 6 个模型的**所有推理任务**（无论网页端 `async` 还是外部接口 `sync`；无论 `queued`、`running`、`succeeded`、`failed`、`cancelled`）**100% 永久写入 PostgreSQL**，取消原 200 条上限淘汰机制，改由服务端标准分页查询。
2. **严禁非结构化媒体（视频 / 图片 / 音频）进数据库**：
   - 数据库**严禁**使用 `BYTEA` 存二进制媒体，也**严禁**把图片/音视频的 Base64 字符串写入 `JSONB`（所有输入端 Base64 / 上传文件在入库前强制清洗为 `{media_type, size_kb, filename}` 轻量摘要）。
   - **纯结构化结果完整入库**：`hy_mt3` 译文、`qwen3_asr` 识别文本与 `SRT/VTT` 字幕文本及词级时间轴、`qwen3_aligner` 强制对齐时间轴均属轻量结构化文本，完整存入数据库永久可查。
   - **非结构化媒体即产即下（过时不候）**：`minimax_h3`（MP4/WebM 视频）、`flux3_klein`（PNG/JPG/WebP 图像）、`bs_roformer`（WAV/MP3/M4A 音轨）仅在数据库中记录文件名、格式、宽高、随机种子、音轨名与字节大小；真实媒体文件仅暂存于当次 Colab 实例本地磁盘供在线预览与**及时下载**。一旦实例停卡回收或文件清理，前端详情页自动展示「临时媒体已随算力会话释放（未下载不保留）」，不占云数据库空间，也不报破图错误。
3. **写库绝不阻塞 GPU 推理**：
   - 采样步（如 `1/20 步`）、生成 token 数等高频实时进度仅在网关内存中更新供 2 秒轮询；
   - PostgreSQL 仅在 **4 个生命周期节点**写入：`任务受理创建 (queued)` → `取得 GPU 开始执行 (running)` → `关键阶段事件追加` → `终态落定 (succeeded / failed / cancelled)`。即便跨网连接云数据库，推理吞吐也是零损耗。

---

## 3. PostgreSQL 规范化表结构设计（共 3 张业务表）

通过 `Alembic` 统一管理版本迁移，不手工拼表：

### 3.1 `gateway_nodes`（算力实例节点表）
记录每次 Colab 启动的网关实例信息，既用于关联某条任务的临时媒体文件是否仍在线可下载，也支持独立前端自动发现最新公网隧道地址：

| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `boot_id` | `VARCHAR(64)` | `PRIMARY KEY` | 网关进程单次启动唯一标识 |
| `gpu_name` | `VARCHAR(128)` | `NOT NULL` | GPU 型号（如 `NVIDIA L4`、`NVIDIA A100-SXM4-40GB`） |
| `vram_total_gb` | `NUMERIC(6,2)` | `NOT NULL DEFAULT 0` | 物理总显存（GiB） |
| `ram_total_gb` | `NUMERIC(6,2)` | `NOT NULL DEFAULT 0` | 系统总内存（GiB） |
| `public_origin` | `VARCHAR(255)` | `NULL` | 当前 Cloudflare Tunnel 公网 HTTPS 根地址 |
| `app_version` | `VARCHAR(32)` | `NOT NULL` | 网关版本号 |
| `git_commit` | `VARCHAR(64)` | `NULL` | 当前代码提交哈希 |
| `status` | `VARCHAR(16)` | `NOT NULL DEFAULT 'online'` | `online` / `offline` |
| `started_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 实例启动时间 |
| `last_heartbeat_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 最近心跳时间（超时未续期自动视为离线） |

### 3.2 `inference_tasks`（AI 推理任务核心主表）

| 字段名 | 类型 | 约束 / 索引 | 说明 |
| :--- | :--- | :--- | :--- |
| `task_id` | `VARCHAR(64)` | `PRIMARY KEY` | 全局唯一任务 UUID hex |
| `node_boot_id` | `VARCHAR(64)` | `REFERENCES gateway_nodes(boot_id)` | 执行该任务的算力实例 `boot_id` |
| `model_id` | `VARCHAR(32)` | `NOT NULL`, `INDEX` | 六模型枚举 ID（`minimax_h3` 等） |
| `mode` | `VARCHAR(16)` | `NOT NULL` | 调用模式：`async` / `sync` |
| `endpoint` | `VARCHAR(128)` | `NOT NULL` | 请求 REST 路径 |
| `status` | `VARCHAR(20)` | `NOT NULL`, `INDEX` | `queued` / `running` / `succeeded` / `failed` / `cancelled` |
| `phase` | `VARCHAR(32)` | `NOT NULL` | 细分阶段（如 `cancelling`、`succeeded`） |
| `idempotency_key` | `VARCHAR(128)` | `NULL`, `INDEX` | 客户端幂等键（防网络抖动重复提交） |
| `request_fingerprint` | `VARCHAR(64)` | `NULL` | 请求参数与上传摘要 SHA-256 指纹 |
| `params_summary` | `JSONB` | `NOT NULL DEFAULT '{}'` | 列表页展示的轻量参数摘要 |
| `request_details` | `JSONB` | `NOT NULL DEFAULT '{}'` | 严格脱敏后的完整入参（零二进制/零长 Base64） |
| `result_payload` | `JSONB` | `NULL` | 纯结构化推理结果与临时媒体元数据（不含二进制流与过期签名） |
| `has_ephemeral_media` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | 是否包含需及时下载的临时图片/音视频产物 |
| `media_files` | `JSONB` | `NOT NULL DEFAULT '[]'` | 临时产物文件名列表（用于在线检测文件是否仍在当前节点可下载） |
| `vram_snapshot` | `JSONB` | `NOT NULL DEFAULT '{}'` | 执行前后 GPU 显存与系统内存对比快照 |
| `error_code` | `VARCHAR(64)` | `NULL` | 失败或取消错误码 |
| `error_message` | `TEXT` | `NULL` | 错误可读说明 |
| `error_details` | `JSONB` | `NULL` | 附加诊断上下文 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()`, `INDEX` | 任务创建时间（联合 `(created_at DESC, task_id DESC)` 分页索引） |
| `started_at` | `TIMESTAMPTZ` | `NULL` | 取得 GPU 开始执行时间 |
| `cancel_requested_at` | `TIMESTAMPTZ` | `NULL` | 用户点击停止时间 |
| `finished_at` | `TIMESTAMPTZ` | `NULL` | 任务到达终态时间 |
| `elapsed_sec` | `NUMERIC(10,2)` | `NULL` | 实际执行耗时（秒） |

### 3.3 `task_timeline_events`（任务执行时间线明细表）
与主表拆分，保证任务列表万人大表翻页依然毫秒级返回，点开详情才拉取步骤时间线：

| 字段名 | 类型 | 约束 / 索引 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `BIGSERIAL` | `PRIMARY KEY` | 自增主键 |
| `task_id` | `VARCHAR(64)` | `NOT NULL REFERENCES inference_tasks(task_id) ON DELETE CASCADE`, `INDEX` | 所属任务 ID |
| `seq` | `INTEGER` | `NOT NULL` | 任务内单调递增事件序号 |
| `stage` | `VARCHAR(64)` | `NOT NULL` | 阶段短标题（如 `等待调度`、`采样推理`、`产物落盘`） |
| `status` | `VARCHAR(16)` | `NOT NULL DEFAULT 'info'` | `info` / `ok` / `warn` / `err` |
| `message` | `TEXT` | `NOT NULL` | 阶段详情文本 |
| `elapsed_sec` | `NUMERIC(10,2)` | `NOT NULL DEFAULT 0` | 距任务创建的相对秒数 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 事件发生精确时间 |

---

## 4. 前后端分离仓库目录架构

在不改动 [AGENTS.md](../AGENTS.md) 规定的 `app/config.py`、`app/services/*`、`app/workers/*` 路径契约的前提下，将前后端彻底解耦为两个清晰边界：

```text
Ai_Studio_Gateway/
├── app/                          # 纯 Python FastAPI 后端 API 服务（移除原 app/static/ 4200 行耦合前端）
│   ├── db/                       # [新增] PostgreSQL 数据库层
│   │   ├── session.py            # SQLAlchemy 2.0 Engine & 连接池（适配 Supabase/Neon Pooler）
│   │   ├── models.py             # GatewayNode / InferenceTask / TaskTimelineEvent ORM 模型
│   │   └── repository.py         # 任务与时间线 CRUD、服务端多维过滤与分页查询
│   ├── core/                     # 四级手动资源管理、模型本地 SSD 缓存与串行队列协调
│   ├── routers/                  # 标准 /api/v1/* 纯 REST JSON 接口
│   ├── schemas/                  # Pydantic v2 请求与响应契约
│   ├── services/                 # 六大模型引擎服务
│   └── workers/                  # Python 3.12 ASR 守护进程、Comfy 受管节点、FUSE 断点传输器
├── alembic/                      # [新增] PostgreSQL 数据库版本迁移脚本目录
├── alembic.ini                   # [新增] Alembic 配置
├── frontend/                     # [新增] Vue 3 + TypeScript + Vite 独立前端工程
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts            # 本地开发 /api 代理与生产构建配置
│   ├── index.html
│   └── src/
│       ├── api/                  # 统一 HTTP 客户端、系统/模型/任务 API 模块与 TS 类型定义
│       ├── assets/               # 原厂 SVG Logo 与 Gemini / Material 3 蓝白灰全局样式令牌
│       ├── stores/               # Pinia 状态仓库（authAndEndpoint、systemResources、activeTasks）
│       ├── router/               # Vue Router（/overview、/workspace/:modelId、/tasks）
│       ├── components/
│       │   ├── layout/           # TopBar（后端地址+密钥配置、遥测状态）、SidebarRail（92px 无红点常驻栏）
│       │   ├── common/           # ResourceControlGroup（已落盘悬浮变红/内存/显存三键）、MarkdownJsonBlock、MediaDropzone（零原生 file input）
│       │   ├── forms/            # 6 个模型的专属参数表单组件（FLUX 参考图与布局框、H3 首尾帧、Hy 术语表、ASR/Aligner 音频、BS MDXC 参数）
│       │   ├── results/          # 6 个模型的结果预览组件（含临时媒体在线可下载 vs 会话已释放友好提示）
│       │   └── tasks/            # TaskDetailModal（4 格摘要、产物预览/过期提示、纵向时间线、防 XSS JSON 代码框）
│       └── views/
│           ├── OverviewView.vue  # 总览仪表盘与 6 模型四级调度卡片阵列
│           ├── WorkspaceView.vue # 模型推理工作台与 API 代码示例双标签视图
│           └── TasksView.vue     # 支持按模型/状态/模式筛选、标准分页与即时下载提示的全量任务中心
└── scripts/                      # 本地双端启停脚本（支持后端 + 前端联调）与 Colab 远端部署脚本
```

**灵活双模部署**：
- **开发与独立部署模式**：`frontend/` 独立运行（`npm run dev` 或部署至 Cloudflare Pages / Vercel 静态托管），顶栏可配置当前 Colab 隧道地址与 `API_KEY`；
- **单隧道一体访问模式**：执行 `npm run build` 后，若 `frontend/dist` 存在，FastAPI 自动在根路径 `/` 托管编译后的静态包并保持 `Cache-Control: no-cache`，打开 Colab 隧道域名即可直接访问新版 Vue 3 控制台。

---

## 5. 分阶段规划与执行计划

开发全程在独立特性分支推进，验收通过后再合入主干，保障现有 v5.0 随时可用。

### Phase 1-1 海外免费 PostgreSQL 实例开通与 ORM 迁移底座

#### No.A-1 开通海外免费 PostgreSQL 并配置双连接串
- 开通海外北美区（`us-east-1`）免费 PostgreSQL 实例（Supabase 或 Neon），获取连接池地址 `DATABASE_URL`（运行时高并发防断连）与直连地址 `DATABASE_DIRECT_URL`（供 `alembic upgrade head` 执行建表迁移）。
- 更新 `app/config.py` 与环境变量契约，支持 `DATABASE_URL` 配置；本地单元测试默认支持隔离 Schema 或内存 SQLite 兼容模式以便无网秒跑回归。

#### No.A-2 建立 SQLAlchemy 2.0 模型与 Alembic 首版迁移
- 新建 `app/db/session.py`、`app/db/models.py` 与 `alembic/` 迁移环境，落地上文 `gateway_nodes`、`inference_tasks`、`task_timeline_events` 3 张规范表及复合分页索引。
- 配置 `pool_pre_ping=True`、`pool_recycle=300` 与 `prepare_threshold=None`，确保云端 Serverless PG 休眠唤醒或 Colab 网络波动时自动透明重连。

---

### Phase 1-2 后端任务全量入库改造与临时媒体生命周期对齐

#### No.A-3 重构 `TaskManager` 对接 PostgreSQL 持久层
- 内存仅保留当前正在排队/执行的活跃任务句柄（`cancel_event`、`cancel_hook`、`future`）与实时采样进度；任务创建、状态流转、时间线事件与终态结果统一通过 `app/db/repository.py` 写入 PostgreSQL。
- 网关启动时自动注册/更新 `gateway_nodes` 当前 `boot_id` 与硬件信息，并将历史遗留于本节点未结束的半途任务收敛为 `failed (gateway_restarted)`；移除旧 `200` 条历史硬淘汰逻辑。

#### No.A-4 非结构化媒体零入库校验与会话有效性标记
- 在入库序列化层增加强校验断言：剥离一切原始 Base64 媒体载荷，仅写入结构化文本结果与媒体文件元数据（`has_ephemeral_media`、`media_files`）。
- 查询任务列表与任务详情（`GET /api/v1/tasks`、`GET /api/v1/tasks/{task_id}`）时，后端自动比对 `task.node_boot_id == CURRENT_BOOT_ID` 且本地输出文件真实存在，动态返回 `media_available: true/false` 与新鲜的 2 小时 HMAC 临时下载 URL；同时扩充接口支持按 `model`、`status`、`mode`、分页 `page / page_size`（或游标）及总条数 `total` 查询。

---

### Phase 2-1 Vue 3 + TypeScript + Vite 前端工程搭建与公共组件抽离

#### No.B-1 初始化 `frontend/` 工程与设计系统迁移
- 初始化 `Vue 3 + TypeScript + Vite + Pinia + Vue Router` 工程，完整迁移 Google Gemini / Material 3 蓝白灰 CSS 变量体系、跨平台字体栈与 5 家原厂 SVG Logo。
- 严格贯彻前端红线：`92px` 常驻无红点左侧栏、**全站零箭头按钮**、**全站零原生裸露 `<input type="file">`**（封装统一的拖拽/按钮触发媒体选择器 `MediaDropzone.vue`）、所有 JSON 统一走防 XSS 高亮加一键复制的 `MarkdownJsonBlock.vue`。

#### No.B-2 状态管理、多节点连接与资源四级控制组件
- 实现 Pinia `systemStore` 与 `authStore`：支持同源自动连接或手动指定远端 Colab 隧道 URL + `API Key`（持久化于 `localStorage`）。
- 封装 `ResourceControlGroup.vue`：100% 保留总览卡片与工作台顶栏一致的四级手动控制体验（包括**已落盘绿底显示、鼠标悬浮变红删除本地缓存**的交互细节，以及 L4 `受管显存（按需迁移）` 字节分布悬浮提示）。

---

### Phase 2-2 六模型独立工作台与全量分页任务中心

#### No.B-3 拆分实现 6 个模型的专属表单与结果预览组件
- 将原 4200 行 JS 中揉在一起的表单与渲染器拆分为 6 组清爽独立的 Vue 组件（`MiniMaxH3`、`Flux3Klein`、`HyMT3`、`Qwen3ASR`、`Qwen3Aligner`、`BSRoFormer`），保留跨页面流转能力（如生图一键送入 H3 首帧、ASR 识别文本一键送入翻译或对齐）与 `F5` 刷新活动任务进度及停止按钮自动恢复。
- 对生成图片、视频、分离音轨的结果区增加醒目的**「及时下载（临时文件随算力实例关闭释放）」**提示按钮。

#### No.B-4 全量分页任务队列页面与高质感详情弹窗
- 重构 `TasksView.vue`：支持按**模型、状态、同步/异步模式**组合筛选，提供标准分页器与总任务数统计，展示全部历史记录。
- 重构 `TaskDetailModal.vue`：保持点击遮罩/`Esc` 关闭、切换归零滚动条、运行中 2s 自动刷新；内嵌 4 格摘要、纵向步骤时间线与 JSON 代码框；当 `media_available=true` 时直接渲染 `<video controls>` / `<audio controls>` / 高清图预览与下载按钮，当 `media_available=false`（历史已关机实例任务）时优雅展示元数据摘要与「临时媒体未保留」状态说明。

---

### Phase 3-1 联调构建、脚本适配与自动化验收

#### No.C-1 本地与 Colab 部署脚本适配
- 更新 `requirements.txt`、`scripts/setup_colab.sh`、`scripts/colab_runtime.py` 与 `scripts/local_gateway.{ps1,sh}`：支持传入 `DATABASE_URL` 启动前自动执行 `alembic upgrade head` 幂等迁移，并支持构建与挂载 `frontend/dist` 生产包。
- 彻底清理旧 `app/static/` 耦合遗留代码，更新 `README.md` 与 `AGENTS.md` 文档说明。

#### No.C-2 端到端全链路验收测试
- **数据库验收**：连接真实海外免费 PostgreSQL，验证 6 模型同步/异步任务写入、时间线关联、重启网关后历史任务 100% 保留、数据库内零二进制/零长 Base64 污染。
- **前端界面验收**：使用内置浏览器工具逐页验证总览四级按钮（「已落盘」悬浮变红清理等）、6 模型表单提交与取消、任务中心筛选翻页、详情弹窗在线媒体播放与历史过期媒体友好提示。
