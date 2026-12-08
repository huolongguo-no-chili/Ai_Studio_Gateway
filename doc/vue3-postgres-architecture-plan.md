# AI Studio Gateway 前后端分离（Vue 3）与 PostgreSQL 统一规范化方案

> **目标定位**：将现有 4200+ 行耦合原生 JS 前端与临时 SQLite 架构，升级为 **Vue 3 + TypeScript + Vite 独立前端工程** 与 **海外免费 PostgreSQL（Supabase 美东 `us-east-1` 已就绪）结构化持久层**。本方案在深度排查现有前后端代码病灶的基础上，坚持**「克制反过拟合、布局零抖动零外滚、跨模型模块高度统一」**三大工程准则。

---

## 1. 现有代码深度病灶诊断（为什么必须统一重构）

通过对现有前端（`index.html` / `styles.css` / `app.js`）与后端 6 模型路由的逐行排查，定位出以下必须根治的结构性问题：

| 痛点现象 | 现有代码真实根因 | 重构根治标准 |
| :--- | :--- | :--- |
| **1. 点「重新检查云盘 / 拉取」卡片变形跳动** | ① 触发失败或拉取时往卡片内动态插入 ~50px 高的 `.stage-progress-box` 盒子；<br>② 底部按钮组动态增删第 4 个「清理缓存」按钮触发 `flex-wrap: wrap` 折成两行，把整排网格撑歪；工作台顶栏下方也会突然弹出 `.ws-progress-banner` 把主舞台往下猛顶。 | **严禁动态插拔进度盒/横幅，严禁增删按钮个数**。固定为**定宽三槽位原位胶囊按钮**，所有进度百分比、流光态与状态切换全部在按钮原尺寸内完成，卡片与顶栏几何尺寸 **1 像素不变**。 |
| **2. 资源拉取中途取消既鸡肋又造出残片** | 磁盘拉取支持中途手动点取消，前端按钮变成 `取消拉取 xx%`，取消后留下半截缓存又冒出额外清理按钮；后端为此多维护一套 `_cancel_events`、`cancel_sync` 与代次校验锁。 | **资源调度层中途禁止手动取消**。一旦点击拉取磁盘、入驻内存或加载显存，按钮原位锁定显示进度直至完成（仅失败后原位允许点击重试），直接砍掉 `/disk/cancel` 前后端整套冗余代码。 |
| **3. 「次要参数」打开后下半截显示不全** | `.settings-scroll` 使用了 `display: flex; flex-direction: column`（子项默认 `flex-shrink: 1`），而 `<details class="adv-group">` 设置了 `overflow: hidden` 且未禁缩，展开瞬间被 Flex 容器强行压扁并被自身 `overflow: hidden` 裁切吃掉，外层滚动条无法触发。 | 右侧参数滚动区改为**纯块级独立纵向滚动容器（`display: block; overflow-y: auto; overscroll-behavior: contain`）**，手风琴面板严禁设 `overflow: hidden` 裁切高度，底部预留充足内边距，展开多长都能丝滑滚到底。 |
| **4. 6 个模型主页长短不一、全屏上下乱滑** | 现有代码把 6 个模型拆成了 3 套割裂骨架（生图底部框、翻译双大框、音频流式长网页），输入框允许无限拉高，结果一多就变成普通长网页整屏上下乱滑；窄屏下甚至把参数栏叠到主舞台下方一起滚。 | **全站锁死 `100dvh` 应用级视口（`html/body { overflow: hidden }`，零浏览器外层滚动条）**。6 个模型 **100% 统一为同一套固定三区骨架**（固定顶栏 + 上方自适应画布/内滚结果窗 & 下方固定吸底输入坞 + 右侧独立内滚参数栏）。 |
| **5. 前后端 6 模型代码各自复制粘贴不统一** | 后端 6 个 `routers/*.py` 重复手写准入检票、幂等校验、双模请求解析与同步/异步分发；前端 `app.js` 与 `specs.js` 把表单、载荷拼装、API 文档表各写一套。 | 后端抽取**唯一推理分发管线 `dispatch_inference`** 收口全部公共逻辑；前端抽取**同源模型元数据契约 + 5 个统一受控原子控件**同时驱动参数栏与 API 文档页。 |

---

## 2. 技术选型与反过拟合减法清单

### 2.1 成熟开源技术栈选型
参照 `tiangolo/full-stack-fastapi-template` 与 `create-vue` 官方最佳实践：

- **海外免费 PostgreSQL（已开通就绪）**：Supabase 美东 `us-east-1`（PostgreSQL 17，项目 `srxnedtfjunhgrhqfkke`），通过 IPv4 Supavisor 连接池直通，与 Colab 北美机房延迟仅 5~20ms。
- **后端数据层**：`SQLAlchemy 2.0 (Mapped 强类型注解)` + `psycopg[binary]>=3.2`（配置 `prepare_threshold=None`、`pool_pre_ping=True` 原生兼容 Supavisor `6543` 事务连接池，完美适配现有 `ThreadPoolExecutor` GPU 工作线程，无跨事件循环死锁） + `Alembic`。
- **前端工程层**：`Vue 3.5 (<script setup>)` + `TypeScript` + `Vite 6` + `Pinia` + `Vue Router 4`。不捆绑臃肿第三方组件库，100% 原生继承并提纯现有 Google Gemini / Material 3 蓝白灰 CSS 变量体系。

### 2.2 反过拟合减法清单（坚决不做多余设计）
1. **砍掉磁盘拉取手动取消链路**：移除后端 `POST /api/v1/system/disk/cancel`、`ModelDiskSyncManager.cancel_sync` 与前端取消拉取交互，资源操作统一遵循「触发 → 锁定原位展示进度 → 终态解锁」。
2. **不做数据库高频心跳轮询线程**：网关仅在进程启动与优雅停机时各写一次 `gateway_nodes` 表；不在后台起定时线程每几秒往海外 PG 刷心跳，节省连接与免费配额。
3. **不做进度百分比落库**：采样步（`step/total`）、生成 token 数、磁盘拷贝 MB/s 全部走网关内存快照秒回；PostgreSQL 只在「创建 `queued` → 开跑 `running` → 阶段事件追加 → 终态 `succeeded/failed/cancelled`」四个低频节点落库。
4. **不记资源操作日志、不建多余附件表、严禁二进制媒体入库**：
   - 磁盘/内存/显存调度动作不写数据库；
   - 视频、图片、音频严禁进库（表级 `CHECK` 已物理锁死单字段字节上限），仅存结构化元数据；媒体文件仅在产出它的算力会话（`task.node_boot_id == CURRENT_BOOT_ID` 且本地文件存在）内提供在线播放与**及时下载**，未下载随停卡自然释放。

---

## 3. 前端统一视觉与锁屏布局规范（核心 UI 铁律）

### 3.1 全站 `100dvh` 视口锁定骨架（彻底终结全屏上下乱滑）

浏览器根容器严格锁定 `height: 100dvh; overflow: hidden`，任何页面切换都不会引起外层视口跳动：

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ 固定顶栏 TopBar (height: 56px, flex-shrink: 0, 永不换行)                      │
│ [Logo AI Studio]                     [算力状态轻胶囊] [后端地址/API Key 胶囊] │
├────────┬─────────────────────────────────────────────────────────────────────┤
│        │  视图 A / C：总览页 & 任务中心（内部单一主容器独立平滑滚动）          │
│ 左侧栏 │ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ │
│ 92px   │  视图 B：6 模型统一工作台 UnifiedWorkspaceShell (height: 100%)       │
│ 常驻   │  ┌────────────────────────────────────────────────────────────────┐ │
│ 无红点 │  │ 工作台固定头栏 (height: 60px, 绝不折行、绝无下方弹出进度横幅)    │ │
│        │  │ [模型图标+名称+单行简介]   [定宽三槽位资源胶囊] [工作台|API文档] │ │
│ [总览] │  ├───────────────────────────────────────────┬────────────────────┤ │
│  ───   │  │ 主舞台 StagePane (flex:1, overflow:hidden) │ 参数栏 SettingsCol │ │
│ [H3]   │  │ ┌───────────────────────────────────────┐ │ (定宽 340px,       │ │
│ [FLUX] │  │ │ 1. 结果视窗 ResultViewport             │ │  height: 100%)     │ │
│ [HyMT] │  │ │ (flex: 1, min-height: 0)              │ │ ┌────────────────┐ │ │
│ [ASR]  │  │ │ · 图像/视频: object-fit:contain 一屏看全│ │ │ 固定小标题+重置 │ │ │
│ [Algn] │  │ │ · 文本/字幕/音轨: 框内独立干净滚动      │ │ ├────────────────┤ │ │
│ [BS]   │  │ │ · 运行中: 画布中央原位展示进度与阶段    │ │ │ 纯块级独立内滚 │ │ │
│  ───   │  │ ├───────────────────────────────────────┤ │ │ display: block │ │ │
│ [任务] │  │ │ 2. 固定吸底输入坞 ComposerDock         │ │ │ overflow-y:auto│ │ │
│        │  │ │ (flex-shrink: 0, 永远钉在底部同一位置)  │ │ │ · 主要参数常驻 │ │ │
│ [复制] │  │ │ [统一输入区/媒体芯片]   [定宽运行/停止] │ │ │ · 次要参数展开 │ │ │
│ [Docs] │  │ └───────────────────────────────────────┘ │ │   100%完整可滚 │ │ │
└────────┴──┴───────────────────────────────────────────┴─┴────────────────────┘
```

1. **6 个模型工作台 100% 统一布局**：
   - 不再搞“生图一个样、翻译一个样、音频又一个样”的 3 套分裂页面。
   - **全部 6 个模型统一采用「上方 `ResultViewport` 结果视窗 ＋ 下方固定吸底 `ComposerDock` 输入坞 ＋ 右侧 `SettingsCol` 独立滚动参数栏」**：
     - `MiniMax-H3` / `FLUX.3`：底部输入坞放 Prompt 文本框（限高 `max-height: 132px` 内部滚动，禁拖拽撑爆页面）与首尾帧/参考图芯片；上方视窗居中一屏展示生成视频/大图与顶部「及时下载」工具条。
     - `Hy-MT3`：底部输入坞放源语言/目标语言快捷切换栏 + 待译原文框（单条/批量模式原位切换）；上方视窗专注展示结构化译文、复制与导出，一屏清清楚楚，按钮永远在右下角顺手位置。
     - `Qwen3-ASR` / `Qwen3-Aligner` / `BS-RoFormer`：底部输入坞放紧凑型拖拽音频选择条（Aligner 附带限高台词输入框）；上方视窗专注展示识别文本、词级时间轴芯片或双轨音频播放器与下载按钮。
2. **右侧参数栏与「次要参数」100% 完整可见**：
   - `.settings-scroll` 采用 `display: block; flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 16px 18px 36px;`；
   - 次要参数折叠组件 `<ParamAccordion>` 仅在折叠态隐藏内容体，展开态**严禁设置 `overflow: hidden` 或固定 `max-height`**，展开后自然撑开滚动内容高度，并可自动微滚确保新展开项直观露头，彻底杜绝显示不全。
   - 中小屏幕（`< 1080px`）下，右侧参数栏平滑切换为**右侧滑出抽屉浮层（Slide-over Drawer）**，绝不把参数栏掉到主舞台底下拼成全屏乱滚长页。

### 3.2 定宽三槽位原位资源胶囊（`<ResourceCapsuleGroup />` —— 零变形、禁中途取消）

总览页每张模型卡片（固定统一卡片高度，描述统一 `2` 行截断 `-webkit-line-clamp: 2`）与工作台顶栏完全共用同一个 `<ResourceCapsuleGroup />` 组件：

- **几何铁律**：固定由 **3 个等高定宽胶囊按钮**（`min-width: 88px; height: 30px; flex-wrap: nowrap`）组成，永远单行排列，**绝不插入第 4 个按钮，绝不在外部插入任何进度条 DOM 框**。
- **原位状态机与进度填充**：
  1. **槽位 1（本地磁盘 SSD）**：
     - 未拉取：`拉取磁盘`（上次失败时带浅红描边，悬浮 Tooltip 查看原因，点击直接重新拉取）；
     - 拉取中：**`disabled` 锁定不可点（禁止中途取消）**，按钮背景使用 CSS 渐变层 `--fill-pct` 随实时进度从左向右原位填充，文字显示等宽数字 `拉取 45%`；
     - 已完成：绿底显示 `已落盘`；仅当未驻留内存/显存且鼠标悬浮时，按钮原位变红（文字不变或微提示，保留既有绿底悬浮变红删除习惯），点击清理本地 SSD 缓存。
  2. **槽位 2（系统内存 RAM）**：
     - 未落盘置灰 `入驻内存` → 已落盘可点 `入驻内存` → 执行中锁定原位流光 `入驻中...`（禁取消）→ 已常驻蓝底 `卸载内存`（悬浮变红）。
  3. **槽位 3（GPU 显存 VRAM）**：
     - 未进内存置灰 `加载显存` → 已在内存可点 `加载显存` → 执行中锁定原位流光 `加载中...`（禁取消）→ 已就绪深绿底 `退回内存`（L4 受管显存悬浮展示 CPU/CUDA 字节分布，悬浮变红点击退回内存）。
- **推理运行/停止按钮同样原位切换**：底部输入坞右下角的主按钮固定最小宽度（`min-width: 124px; height: 38px`），空闲时为蓝色主按钮（如 `生成图像`），提交运行后**在同一个按钮位置**无缝变为红色描边 `停止任务 · 38%`（仅 AI 推理任务保留安全点停止能力），页面零位移。

---

## 4. 前后端模块大一统架构设计

### 4.1 后端统一架构（收口重复路由与持久化）

```text
app/
├── db/
│   ├── session.py         # SQLAlchemy 2.0 Engine（psycopg v3, prepare_threshold=None, pool_pre_ping=True）
│   ├── models.py          # GatewayNode / InferenceTask / TaskTimelineEvent（与云端已建 3 张表严格映射）
│   └── repository.py      # 统一任务落库、时间线追加、多维筛选与标准分页查询（page, page_size, total）
├── core/
│   ├── dispatcher.py      # [核心统一模块] 收口 6 模型的准入预检、幂等校验、双模媒体解析、入参脱敏、同步/异步派工与临时文件清理
│   ├── model_cache.py     # 本地 SSD 清单与只进不退 FUSE 拉取（移除 cancel_sync 冗余取消逻辑）
│   ├── vram_manager.py    # 四级资源状态机与分级物理探针
│   └── task_manager.py    # 内存活跃执行句柄（实时进度 + 推理取消钩子） + 调用 db.repository 持久化关键节点
├── routers/               # 6 个模型路由瘦身为极简声明层（每个文件仅 30~45 行，统一调用 dispatcher.dispatch_inference）
├── schemas/               # 统一分页响应 PageResponse[T]、统一资源快照与 6 模型 Pydantic Schema
└── services/ & workers/   # 保持既有 6 大模型底层引擎契约不变
```

**统一接口契约规范**：
- `GET /api/v1/tasks`：统一支持 `page`（默认 1）、`page_size`（默认 20，最大 100）、`model`、`status`、`mode`（`sync/async`）、`active`（`true` 时一次返回全部活跃任务供前端 `F5` 恢复），返回 `{ items, total, page, page_size }`，彻底取代原 200 条淘汰旧列表。
- 任务对象统一附带布尔字段 `media_available`：后端按 `task.node_boot_id == CURRENT_BOOT_ID and all_files_exist_locally` 实时计算；为 `true` 时签发 2 小时有效 HMAC 签名下载链接，为 `false` 时链接置空，前端据此精准渲染播放器或「临时媒体已随算力会话释放」提示。

### 4.2 前端 Vue 3 统一模块架构（同源配置驱动，拒绝 6 套重复代码）

```text
frontend/
├── index.html
├── package.json
├── tsconfig.json
├── vite.config.ts
└── src/
    ├── api/
    │   ├── client.ts              # 统一 Fetch 封装（自动带 X-API-Key、动态算力 BaseURL、统一解析 GatewayError）
    │   ├── system.ts              # health / models / disk / ram / vram 接口
    │   └── tasks.ts               # 统一任务提交（JSON / FormData 自动切换）、分页查询、详情与推理停止
    ├── specs/
    │   └── models.ts              # [单一事实来源] 6 模型的元数据、主要/次要参数 Schema、默认值、示例与 API 文档字段表同源定义
    ├── stores/
    │   ├── connection.ts          # API Key 与后端地址管理
    │   ├── resources.ts           # 6 模型磁盘/内存/显存快照与轮询协调
    │   └── workspace.ts           # 6 模型表单状态、活跃任务恢复与跨模型一键送入（如生图送 H3 首帧、ASR 送翻译/对齐）
    ├── components/
    │   ├── layout/
    │   │   ├── AppShell.vue               # 100dvh 锁屏顶层框架（TopBar + 92px SidebarRail + RouterView）
    │   │   └── UnifiedWorkspaceShell.vue  # 6 模型共用的固定头栏 + 结果视窗 + 吸底输入坞 + 独立滚动参数栏骨架
    │   ├── common/
    │   │   ├── ResourceCapsuleGroup.vue   # 定宽三槽位原位进度胶囊（零变形、禁取消、已落盘悬浮变红删除）
    │   │   ├── MediaPicker.vue            # 统一无原生框拖拽/本地/URL/Base64 媒体选择器与芯片预览
    │   │   ├── MarkdownJsonBlock.vue      # 统一防 XSS JSON 语法高亮 + 一键复制代码框
    │   │   └── ModelApiDocPane.vue        # 基于 specs/models.ts 自动生成 cURL/Python/TS 实时代码与参数文档（6 模型共用 1 个组件）
    │   ├── controls/                      # 5 个统一受控参数控件
    │   │   ├── ParamSlider.vue
    │   │   ├── ParamChips.vue
    │   │   ├── ParamSwitch.vue
    │   │   ├── ResolutionRatioPicker.vue  # H3 与 FLUX 共用的清晰度+画幅比例网格选择器
    │   │   └── ParamAccordion.vue         # 无 overflow 裁切隐患的「次要参数」手风琴容器
    │   ├── stage/                         # 仅按差异化的输入坞与结果预览轻量定制
    │   │   ├── VisualStage.vue            # FLUX.3 & MiniMax-H3 共用视觉画布（自适应一屏预览 + 立即下载条）
    │   │   ├── TranslateStage.vue         # Hy-MT3 译文视窗与语言栏输入坞
    │   │   ├── AudioStage.vue             # ASR / Aligner / BS-RoFormer 共用音频输入坞与字幕/音轨结果视窗
    │   │   └── EphemeralMediaNotice.vue   # 统一的「及时下载提醒 / 历史会话临时媒体已释放」状态组件
    │   └── tasks/
    │       └── TaskDetailModal.vue        # 统一 4 格指标摘要、在线预览/过期说明、纵向时间线、JSON 代码框弹窗
    └── views/
        ├── OverviewView.vue               # 统计仪表盘 + 等高对齐 6 模型卡片网格
        ├── WorkspaceView.vue              # 动态装配 UnifiedWorkspaceShell（切换 6 模型如丝般顺滑、零跳动）
        └── TasksView.vue                  # 多条件筛选 + 标准分页的全量 PostgreSQL 任务中心
```

> **统一化收益对比**：原前端 4235 行面条代码里，6 个模型的 API 文档渲染、参数绑定、上传逻辑、资源按钮与进度条各自散落重复；新架构下 **6 个模型共用 1 个工作台外壳、1 个 API 文档组件、1 套三槽位资源胶囊、5 个参数控件和 3 类结果视窗**，单个组件平均仅 80~180 行，结构高度统一、改一处全站生效。

---

## 5. PostgreSQL 云端数据库现状（Phase 1-1 已完成就绪）

海外免费数据库已在 Supabase 美东区（`us-east-1`，项目 `srxnedtfjunhgrhqfkke`）实机建好并通过双端口 TLS + SCRAM-SHA-256 读写验收：
- 已就绪表：`public.gateway_nodes`、`public.inference_tasks`（含物理防大体积 Base64/二进制 `CHECK` 约束与 6 个复合/部分索引）、`public.task_timeline_events`（含级联删除与 `(task_id, seq)` 唯一索引）；
- 安全策略：全部开启 RLS，封锁公开匿名访问，仅授权最小权限角色 `gateway_app` 通过 IPv4 连接池访问；
- 本机私有连接配置已备份于 `~/.ai-studio-gateway/database.env`（不入 Git 仓库）。

---

## 6. 分阶段实施路线图（确认后按序推进）

### Phase 1-1 海外免费 PostgreSQL 开通与建表验收（✅ 已完成）
- **No.A-1**：开通美东 `us-east-1` PostgreSQL 17 免费实例，配置 `gateway_app` 最小权限角色与 IPv4 Supavisor 连接池。
- **No.A-2**：落地 3 张规范表、索引、防二进制入库约束与 RLS 策略，完成公网加密连通性实测。

### Phase 1-2 后端统一分发管线、去取消减负与 PostgreSQL 持久层接入
- **No.A-3**：新增 `app/db/`（`SQLAlchemy 2.0 + psycopg[binary] + Alembic` 基线对齐），重构 `TaskManager` 将全部 6 模型同步/异步任务与步骤时间线实时落入 PostgreSQL，移除 200 条上限淘汰，扩充 `GET /api/v1/tasks` 标准分页与多维过滤，并附带 `media_available` 会话有效性计算。
- **No.A-4**：移除 `/api/v1/system/disk/cancel` 与 `cancel_sync` 冗余取消链路；新增 `app/core/dispatcher.py` 统一收口 6 条模型路由的检票、幂等、媒体解析、入参 Base64 清洗与临时文件回收。

### Phase 2-1 Vue 3 锁屏底座、定宽原位资源胶囊与统一控件库
- **No.B-1**：初始化 `frontend/`（Vue 3 + TS + Vite + Pinia + Vue Router），实现 `100dvh` 零外滚 `AppShell.vue`、`UnifiedWorkspaceShell.vue` 与无 Flex 压扁裁切隐患的独立滚动右侧参数栏（包含中小屏抽屉适配）。
- **No.B-2**：实现定宽三槽位原位进度组件 `ResourceCapsuleGroup.vue`（禁中途取消、零卡片变形、保留绿底「已落盘」悬浮变红清理交互）、5 个统一参数原子控件、`MediaPicker.vue`、`MarkdownJsonBlock.vue` 与同源驱动的 `ModelApiDocPane.vue`。

### Phase 2-2 六模型统一工作台视图与全量分页任务中心
- **No.B-3**：基于 `specs/models.ts` 单一配置源装配 `OverviewView.vue`（等高稳态卡片网格）与 6 模型 `WorkspaceView.vue`（视觉/翻译/音频三类舞台视图 + 固定吸底输入坞 + 运行/停止同尺寸原位按钮 + 临时媒体及时下载提示）。
- **No.B-4**：实现 `TasksView.vue`（连接 PostgreSQL 全量历史，支持按模型/状态/模式筛选与标准分页）及 `TaskDetailModal.vue`（在线媒体预览播放 vs 历史已释放会话友好说明）。

### Phase 3-1 双端构建集成、脚本更新与浏览器全屏实测验收
- **No.C-1**：更新 `.gitignore`（保护 `.env*`）、`requirements.txt`、本地与 Colab 启动脚本，移除旧 `app/static/` 耦合目录，支持 FastAPI 自动托管 `frontend/dist` 生产构建包。
- **No.C-2**：连接美东 PostgreSQL 数据库与本地浏览器工具逐页实测验收：**核验点击磁盘/内存/显存任意状态切换卡片 0 像素变形、展开全部 6 模型「次要参数」100% 完整滚到底、6 模型主页面 0 外层乱滚、全量任务入库且 0 二进制污染**，全部通过后统一合并推送。
