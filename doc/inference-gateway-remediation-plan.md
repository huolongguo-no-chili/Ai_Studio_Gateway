# AI Studio Gateway 推理网关整改与验收方案

评审日期为 2026-12-07。代码基线为 `main@9abeec3`，覆盖重构 `6189115` 与自查修复 `9abeec3`。适用环境为 Colab 单 GPU、主环境与独立 Python 3.12 ASR 环境、本地 NVMe、Google Drive 和 Cloudflare Tunnel。下文的路径可从仓库直接查阅。后续代码变动时，请在固定快照中对照行号。[项目架构约束](../AGENTS.md) · [重构差异](https://github.com/huolongguo-no-chili/Ai_Studio_Gateway/commit/6189115768dd1b28ddacfc7b97aa433add51bac2) · [验收基线永久快照](https://github.com/huolongguo-no-chili/Ai_Studio_Gateway/tree/9abeec3d50fd27d4dc4b06a966a98ef474fc819e)

## 1. 验收结论与实施顺序

**当前结论为不通过。** 工作台提交可在发请求前抛异常，重复取消磁盘任务可锁住整个磁盘管理器。即使绕开界面，部分引擎也会在推理中重新加载权重，或者仅凭逻辑标志报告显存就绪。六条要求中，有多条能由静态代码直接判定未满足。L4 上模型回迁的发生率、实际吞吐、峰值显存及中断时延仍需按第 7 节实测。

| 验收要求 | 基线判断 | 决定性证据 | 放行条件 |
| --- | --- | --- | --- |
| Drive → SSD → RAM → VRAM 四级门槛 | ❌ 不符合 | 关闭缓存或挂载路径未匹配可返回源目录。H3 用 GPU 预热完成 RAM 入驻。BS 设备迁移失败可从盘重建 CUDA 模型。[路径解析 L247](../app/core/model_cache.py#L247) · [H3 L410](../app/services/minimax_h3.py#L410) · [BS L196](../app/services/bs_roformer.py#L196) | 每次晋级只能使用上一级持有的已验证资源。SSD 验证通过后，Drive 离线仍可加载本地权重。 |
| 手动卸载、多模型共存、默认退回内存 | ❌ 不符合 | 调度器可登记多个模型，但退回 RAM 失败会转完整卸载。ASR 参数变化会替换实例。[卸载 L751](../app/core/vram_manager.py#L751) · [ASR L195](../app/workers/asr_daemon.py#L195) | 资源不足时返回占用清单。失败后保留现场并复探，邻居模型实例和设备位置稳定。 |
| 方案 A 推理守门 | ❌ 不符合 | 执行锁内有探针，但异步路由可先返回任务收据。时间戳依赖也可在执行中构建。[执行锁 L496](../app/core/vram_manager.py#L496) · [FLUX 路由 L86](../app/routers/flux3_klein.py#L86) · [ASR L222](../app/workers/asr_daemon.py#L222) | 提交和派工双重核验，所有必需模型就绪后才可运行。被拒请求的引擎调用数为零。 |
| 磁盘拉取可见、可停、可续传、可清理 | ⚠️ 部分缺陷 | 已有多文件并发和进度字段。未完成文件以 `wb` 写入且异常时删除，完成文件主要按大小复用，清理与拉取之间存在竞态。[复制 L451](../app/core/model_cache.py#L451) · [清理 L581](../app/core/model_cache.py#L581) | 能续传同一大文件，识别同名同大小替换，半成品永远不能加载。吞吐有可复核的对照数据。 |
| 排队与运行中任务随时可停止 | ❌ 不符合 | 排队态有取消检查。进入运行态后可能卡在 GPU 锁、守护进程读管道或整段分离调用。[队列 L295](../app/core/task_manager.py#L295) · [执行锁 L486](../app/core/vram_manager.py#L486) · [ASR RPC L213](../app/services/qwen3_asr_client.py#L213) · [BS L299](../app/services/bs_roformer.py#L299) | 排队取消零执行。运行取消有目标引擎确认、唯一终态和产物清理，下一任务及共存模型不受影响。 |
| 全链路真实进度与物理位置 | ❌ 不符合 | FLUX 激活钩子可将逻辑状态置为就绪，H3 采用聚合显存阈值。工作台任务映射仅在页面内存中，进度函数还读了未定义变量。[FLUX L259](../app/services/flux3_klein.py#L259) · [H3 L79](../app/services/minimax_h3.py#L79) · [工作台 L155](../app/static/app.js#L155) · [进度 L2886](../app/static/app.js#L2886) | 百分比有计量单位，未知阶段有心跳，探针失联会显示数据年龄。刷新后按任务 ID 恢复进度和停止按钮。 |

实施分两阶段。**Phase 1-1 至 1-3** 修复正确性、模型适配与公网准入。**Phase 2-1 至 2-3** 完成传输提速、界面恢复和运维收口。第一批为 **No.A-1**，可用本地模拟验证。恢复公网和宣告六条需求通过，分别使用第 8 节的放行条件。

## 2. 问题登记与追踪

P0 会阻断操作、破坏手动驻留契约或使公网管理凭据失去隔离。P1 影响运行可靠性、产物正确性或可观测性。P2 影响性能选型、可重复部署与长期维护。同一编号可涉及多个模块。

| 级别 / 编号 | 触发路径、后果与根因 | 基线位置 | 设计批次 |
| --- | --- | --- | --- |
| P0-01 | 工作台先禁按钮并渲染，再进入提交的异常处理。阶段函数读取未声明的 `sync`，相应分支还返回 HTML，调用者期望 `{text,pct}`。六模型共用渲染路径，用户可能看见按钮锁住而服务端未收到请求。 | [提交 L2823](../app/static/app.js#L2823) · [阶段 L2884](../app/static/app.js#L2884) · [调用 L3150](../app/static/app.js#L3150) | No.A-1 |
| P0-02 | 对空闲或已结束的磁盘拉取点取消，持有普通锁时再次通过 getter 取同一把锁。后续同步、清理及读取磁盘状态的健康查询可一起阻塞。 | [锁 L104](../app/core/model_cache.py#L104) · [读状态 L121](../app/core/model_cache.py#L121) · [重入 L572](../app/core/model_cache.py#L572) | No.A-1 |
| P0-03 | 单按字符串识别 FUSE、缓存环境开关可直返源目录。部分服务重新查询云盘，部署脚本提前创建指向 Drive 的 Comfy 链接。误配缓存根时清理还可能越过本地边界。 | [路径 L34](../app/core/model_cache.py#L34) · [解析 L253](../app/core/model_cache.py#L253) · [初始链接 L56](../scripts/setup_colab.sh#L56) · [H3 修链 L217](../app/services/minimax_h3.py#L217) · [BS 查源 L71](../app/services/bs_roformer.py#L71) | No.A-2 |
| P0-04 | H3 冷入 RAM 有 10 GiB 临时显存门槛。同一预热图跑完 VAE 后可能回迁，探针按进程保留显存或整卡占用推测 UNET。两种误判分别会开放错误的推理或让手动激活失败。 | [预热图 L304](../app/services/minimax_h3.py#L304) · [阈值 L139](../app/services/minimax_h3.py#L139) · [入 RAM L410](../app/services/minimax_h3.py#L410) · [复核 L706](../app/core/vram_manager.py#L706) | No.A-3、No.A-5 |
| P0-05 | FLUX 将启用动态卸载视作显存激活，退回 CPU 时可吞掉异常。BS 过滤构造参数可能丢掉纯 CPU 设置，设备迁移失败或非默认推理配置可触发从盘重建。 | [FLUX 激活 L263](../app/services/flux3_klein.py#L263) · [退回 L285](../app/services/flux3_klein.py#L285) · [BS 构造 L134](../app/services/bs_roformer.py#L134) · [热路径 L297](../app/services/bs_roformer.py#L297) | No.A-3、No.A-5 |
| P0-06 | ASR 请求切换时间戳、生成长度或批量参数，守护进程可卸载重建 ASR。独立 Aligner 已加载时仍可能再创建内嵌对齐器。长调用占着 RPC 读管道，共用进程的异常退出还会影响另一模型。 | [ASR 客户端 L419](../app/services/qwen3_asr_client.py#L419) · [守护进程 L185](../app/workers/asr_daemon.py#L185) · [构建 L228](../app/workers/asr_daemon.py#L228) · [RPC L205](../app/services/qwen3_asr_client.py#L205) · [卸载 L286](../app/services/qwen3_asr_client.py#L286) | No.A-4、No.A-5 |
| P0-07 | 异步提交晚于收据才检查驻留。OOM 回滚可能失败却报告已保留，默认降级失败可改做完整卸载，RAM 卸载还会先改登记。调用方因错误状态继续派工或丢失热模型。 | [H3 路由 L63](../app/routers/minimax_h3.py#L63) · [OOM L675](../app/core/vram_manager.py#L675) · [退回 L751](../app/core/vram_manager.py#L751) · [卸内存 L803](../app/core/vram_manager.py#L803) | No.A-2、No.A-3 |
| P0-08 | 公网默认配置向浏览器提供可复用的管理凭据，生成的产物 URL 还携带全权密钥，可能随预览、历史与日志传播。轮询链接的鉴权语义也不统一。 | [浏览器 L469](../app/static/app.js#L469) · [配置 L55](../app/config.py#L55) · [产物链接 L59](../app/auth.py#L59) · [轮询链接 L148](../app/core/task_manager.py#L148) | No.A-6 |
| P1-01 | 文件内顺序读 FUSE，取消会丢整段未完成大文件。枚举错误可跳过，按大小跳过同名替换，短读至 EOF 后可过早发布。清理先查后删且忽略删除错误，各模型独立计算剩余空间。 | [枚举 L63](../app/core/model_cache.py#L63) · [命中 L358](../app/core/model_cache.py#L358) · [空间 L384](../app/core/model_cache.py#L384) · [发布 L475](../app/core/model_cache.py#L475) · [删除 L607](../app/core/model_cache.py#L607) | No.A-2、No.B-1 |
| P1-02 | 等 GPU 锁期间无法及时取消。同步请求走独立执行路径。取消与成功写入之间有窗口。按模型识别进度、重复运行中断钩子或在中断确认前放行下一任务，会串任务或遗留子进程。 | [锁 L486](../app/core/vram_manager.py#L486) · [取消 L211](../app/core/task_manager.py#L211) · [终态 L324](../app/core/task_manager.py#L324) · [同步入口 L418](../app/core/task_manager.py#L418) · [H3 中断 L356](../app/services/minimax_h3.py#L356) | No.A-4 |
| P1-03 | 状态读写跨不同锁、探针缓存缺少进行中合并。探针异常可抹去登记。内存、显存固定折扣不能覆盖临时副本、解码、上下文及邻居的真实峰值。 | [探针异常 L283](../app/core/vram_manager.py#L283) · [合并 L312](../app/core/vram_manager.py#L312) · [RAM 估算 L382](../app/core/vram_manager.py#L382) · [VRAM 估算 L410](../app/core/vram_manager.py#L410) | No.A-3 |
| P1-04 | FLUX 回调可能未被对应模块使用，捕获任意 `TypeError` 后重跑整张图。Hy 长文本只有样本间进度，BS 的取消检查包在整段分离外，H3 轮询历史失败可留下队列工作。 | [FLUX L402](../app/services/flux3_klein.py#L402) · [重跑 L426](../app/services/flux3_klein.py#L426) · [Hy L288](../app/services/hy_mt3.py#L288) · [BS L299](../app/services/bs_roformer.py#L299) · [H3 L788](../app/services/minimax_h3.py#L788) | No.A-4、No.A-5 |
| P1-05 | F5 清空工作台 `runs`，轮询异常缺少反馈，磁盘失败分支提前返回会隐藏恢复操作。异步资源受理仍可强查 FUSE，超时后客户端难以判断是否该重试。 | [启动 L4132](../app/static/app.js#L4132) · [任务轮询 L2978](../app/static/app.js#L2978) · [失败按钮 L787](../app/static/app.js#L787) · [异步受理 L893](../app/core/vram_manager.py#L893) | No.A-1、No.A-2、No.B-2 |
| P1-06 | 两份脚本按命令行模式发 TERM/KILL，等待时间固定。端口上任意同路径 200 或日志出现隧道 URL，都不足以确认新实例及公网已经接通。 | [Shell 清理 L303](../scripts/colab_remote.sh#L303) · [本地健康 L344](../scripts/colab_remote.sh#L344) · [隧道 L375](../scripts/colab_remote.sh#L375) · [PowerShell L458](../scripts/colab_remote.ps1#L458) · [隧道 L530](../scripts/colab_remote.ps1#L530) | No.B-3 |
| P2-01 | 依赖只有下限或跟随上游 HEAD，两套运维入口维护重复逻辑。CLI 把源端 `disk_ready` 显示成磁盘 READY，难以复现卡型和依赖差异。 | [依赖 L12](../requirements.txt#L12) · [安装 L50](../scripts/setup_colab.sh#L50) · [Shell L412](../scripts/colab_remote.sh#L412) · [PowerShell L573](../scripts/colab_remote.ps1#L573) | No.B-2、No.B-3 |

## 3. Phase 1-1 恢复入口，封住存储与驻留绕行

### No.A-1 工作台提交与磁盘取消

1. 将阶段展示函数约束为单一返回类型 `{text, pct}`。磁盘失败从资源快照读取，提交/推理进度从指定任务读取。提交从组装、首次渲染到请求都受异常收尾保护。失败或网络恢复后重新计算按钮状态，同一次点击只创建一个请求。
2. 取消接口在一次锁持有期间取快照、设置事件或判定终态，再释放锁并返回。空闲、已完成、已取消和重复点击都快速返回同一操作的当前状态。在修复自锁的同时保留互斥修改，避免用可重入锁掩盖检查与更新之间的竞态。
3. 第一批本地验收使用六模型提交夹具、磁盘空闲及终态夹具，以及有超时上限的并行健康查询。覆盖失败后的重试/清理按钮。结果应为每次有效提交一个请求、每次取消有答复、健康查询可继续。对应 No.C-1。

**2026-12-07 本地实施记录。** No.A-1 已修复提交异常、跨工作台按钮绑定和磁盘取消自锁。`GET /api/v1/tasks/{task_id}` 现在可返回该任务正在执行的阶段及百分比，工作台与详情使用同一份数据。No.C-1 使用隔离的 Chromium 和 CPU 夹具验证。后端回归可运行 `python -m unittest discover -s tests`，浏览器回归在安装了 `playwright-core` 及配套 Chromium 的 Node 环境运行 `node --test tests/workspace.test.cjs`。[后端用例](../tests/test_resource_progress.py) · [工作台用例](../tests/workspace.test.cjs)

### No.A-2 SSD 是唯一权重入口，提交与派工双重准入

- 统一权重解析。生产模式将六模型绑定到 `/content/model_cache/<model_id>`。启动时解析真实路径和挂载信息，验证 SSD 根、源根互不包含，软链接解析后仍在允许的本地目录。发现错挂、越界或无法验证则阻止加载和清理。开发夹具须显式指定本地受管根。对 H3 五个链接逐一核对目标，遇到同名普通文件或修链失败给出错误。
- 每个模型维护已提交的本地清单，记录必需相对路径、大小、来源版本、可用校验和及验证时间。显式拉取/刷新负责访问源端。启动恢复与日常读状态只读 SSD 清单，加载前验证其本地完整性。将 BS、ASR 时间戳及 H3 准备流程里的 Drive 权重检查收敛到此处。既有产物导出路径另计 I/O，权重热路径应有零次 Drive 打开或扫描。[本地状态 L155](../app/core/model_cache.py#L155) · [BS L71](../app/services/bs_roformer.py#L71) · [ASR L422](../app/services/qwen3_asr_client.py#L422)
- 资源操作与六条业务路由共用准入检查。在解析必需请求元数据后、昂贵媒体处理和入队前检查 SSD、RAM、GPU 和依赖。获得执行权后核对模型代次和新鲜探针。适配 JSON、表单、上传，校验请求大小。涉及已接收的临时文件时统一回收。HTTP 受理路径使用本地有界快照，探针过期时限时刷新或返回可重试状态。[H3 L63](../app/routers/minimax_h3.py#L63) · [FLUX L86](../app/routers/flux3_klein.py#L86) · [Hy L54](../app/routers/hy_mt3.py#L54) · [ASR L78](../app/routers/qwen3_asr.py#L78) · [Aligner L78](../app/routers/qwen3_aligner.py#L78) · [BS L76](../app/routers/bs_roformer.py#L76)
- 为复制、清理、发布、装载及持有中的模型建立互斥关系。清理同时检查驻留、运行和进行中的资源操作。多模型清理按固定模型 ID 顺序预占，任何一项冲突先列明冲突再返回。空间由同一 SSD 预算预留，包含未完成块、校验与替换峰值。启动清理前后都确认路径和删除结果，响应区分已删除、失败及实际回收量。

| 动作 | 准入 | 成功承诺 / 失败反馈 |
| --- | --- | --- |
| 拉取 / 恢复 / 清理 | 本地受管根有效，操作获得该模型磁盘租约和足够空间 | 返回操作 ID。全部权重发布后才置 `local_disk_ready=true`。清理只作用于指定本地缓存。 |
| SSD → RAM | 本地清单已提交且完整，RAM 预算足够 | CPU 权重可寻址、可复用。缺 SSD 用 `409 local_disk_not_ready`。纯 CPU 路径不可用时说明引擎能力。 |
| RAM → VRAM | 本地已就绪且持有该模型 CPU 实例，VRAM 峰值预算足够 | 同一套权重迁移后按组件核验。缺 RAM 用 `409 ram_required`。 |
| 推理 | 目标和本次必需依赖物理就绪且无冲突迁移 | 未就绪立即返回 `409 model_not_in_vram` 或新码 `dependency_not_ready`。受理后至执行前失效，任务记失败及同一原因。 |
| VRAM → RAM / RAM → 卸载 | 获取目标独占租约。退回前先预算 RAM | 保留 `keep_in_ram=true` 默认语义。失败记录观察到的状态和处置选项。完整卸载需用户明确选择。 |

沿用现有路由、模型 ID、文件名、同步 REST 默认值和 v1 状态枚举。异步操作在受理时返回 202 和 ID。既知非法动作直接返回 409。同步错误和异步失败携带同构的 `code`、`message`、`details`，包括模型、缺失依赖、占用者、观测时间和 `next_action`。容量错误同时列出已知模型及未归属的进程占用，避免让用户释放错误对象。[系统路由 L179](../app/routers/system.py#L179) · [资源异常快照 L998](../app/core/vram_manager.py#L998) · [现有契约 L29](../app/schemas/common.py#L29)

**接口落点。** `POST /api/v1/system/disk/sync` 应在登记操作后把 FUSE 枚举交给 worker，当前实现仍在返回前强查源目录。`/disk/cancel` 与 `/disk/clear` 可增加可选操作代次，防止旧标签误取消新拉取。`/ram/preload`、`/vram/preload`、`/vram/unload`、`/ram/unload` 统一复用已有资源操作 `op_id`。`GET /api/v1/system/health` 与 `/api/v1/system/models` 须从同一带代次快照派生，协调顶层 `disk_ops`、逐模型 `disk_sync`、`device_detail` 和两张驻留清单的语义。同步更新 Pydantic response model 和前端读取方，防止新增字段在序列化时丢失。[拉取入口 L140](../app/routers/system.py#L140) · [受理前检查 L282](../app/core/model_cache.py#L282) · [健康响应 L65](../app/routers/system.py#L65) · [模型响应 L97](../app/routers/system.py#L97) · [资源操作契约 L91](../app/schemas/common.py#L91)

## 4. Phase 1-2 统一驻留事务和真实取消

### No.A-3 物理探针、容量预算与失败恢复

对外维持未加载、RAM 常驻、VRAM 驻留三种稳定状态。为每个模型附加 `operation_id`、`generation`、`phase`、`observed_at`、`evidence_status`、`inference_ready`。混合放置、探针超时、迁移中是诊断信息。此时界面显示实际组件分布或“位置待确认”、上次确认时间，并关闭推理。既有 `in_ram`、`in_vram` 与两张驻留清单只发布已确认且互斥的事实。容量计算仍为位置未明的模型保留预算。

| 生命周期 | 设计与验证 |
| --- | --- |
| 采集 | 模型适配器报告各必需组件、参数和 buffer 的 CPU/CUDA 字节、权重版本、进程身份、实例代次。结合 PyTorch allocated/reserved、NVML 按 PID 占用、进程 RSS/PSS、映射和系统可用 RAM 交叉验证。整卡用量、进程存活、逻辑布尔值和 Linux 文件页缓存都不足以单独证明某个模型可用。 |
| 迁移 | 按“预留容量 → 记录迁移代次 → 在锁外执行引擎操作 → 重新采样 → 提交新状态”执行。所有资源登记写入经同一把状态锁。健康检查共享进行中的探针结果，防止晚返回的旧快照覆盖新代次。不得持有状态或任务字典锁等待 GPU、FUSE、HTTP、IPC 或子进程。 |
| 预算 | 以权重 dtype/分片、额外副本、设备上下文、推理工作区及保留余量估计每一操作的增量峰值。RAM 用系统可用值，并在存在 cgroup 限额时取可用上限。VRAM 采设备实际空闲并扣除尚未兑现的本服务预留。按卡型、精度、长宽/帧数、token 或音频窗口记录峰值。H3/FLUX 的 L4 特例单独建档。 |
| OOM / 部分迁移 | 保留原模型引用，对本操作移动过的组件逐件恢复并复探。统一处理普通异常、已封装的 OOM 和适配器错误。能确认 RAM 时才报告“已退回”。无法确认则记录组件位置、原始错误和恢复错误，拒绝后续推理，提供仅针对该模型的手动恢复。任何自动回滚都限于本次迁移，不能牺牲邻居。 |
| 降级与共存 | 从 VRAM 退回前验证 RAM 余量，退回、完整卸载后分别验收。以可用资源决定共存数量，允许多模型驻留、单 GPU 串行执行。推理临时张量、模型权重、分配器缓存分别记账，避免把正常保留池误判为泄漏。 |

基线 RAM 阈值实际为 `max(1, hint × 0.72) + 2` GiB，普通显存为 `max(1, hint × 0.78)` GiB，L4 上 FLUX 和 H3 分别使用 3.5 和 12 GiB。H3 冷入 RAM 另查 10 GiB。它们既可能提前拦下可行操作，也可能放过峰值 OOM。三类卡都需要标定。应保存预估值、实测峰值、余量和拒绝原因。阈值调整以样本为据。PyTorch 的已分配量与缓存分配器的保留量可分别观测。[预算代码 L382](../app/core/vram_manager.py#L382) · [卡型分支 L421](../app/core/vram_manager.py#L421) · [PyTorch CUDA 内存管理](https://docs.pytorch.org/docs/2.9/notes/cuda.html#memory-management)

### No.A-4 统一同步/异步票据、取消确认与临时文件所有权

1. 同步 REST、异步队列及互斥的 GPU 资源操作经过同一公平调度入口。同步调用等待自己的票据，异步立即领取 ID。等待计算权期间维持 `queued`，工作线程采用可取消的条件等待。取到执行权后再次检查取消、驻留和依赖，再调用引擎。每次执行固定 `task_id`、`generation`、目标引擎句柄和临时文件清单。
2. 排队取消原子摘除票据并立刻写入 `cancelled`。运行中取消只发一次有归属的停止信号，先返回收到请求。v1 保持 `status=running`，附 `phase=cancelling`、`cancel_requested_at`。收到引擎停止确认、子进程退出并完成必要清理后，写入 `engine_stopped_at` 和 `cancelled`。取消超过安全点预算则显示等待原因、已用时间，继续隔离该执行权。
3. 终态写入与公开产物索引使用同一提交判定。成功先提交，晚到的取消返回已有结果。取消先被接纳，丢弃暂存产物并确认停机后收束到取消。异常、重复取消与迟到回调按 ID 和代次核对，重复请求不得再次发全局中断。GPU 完成推理不要求卸载权重。
4. 上传、解码、推理、转码各阶段登记临时文件和子进程的所有者。排队取消、提交拒绝、运行取消、异常、超时和启动恢复都有清理入口。历史记录保留脱敏参数、模式、时间线、快照及错误。引擎失联时先标记失联并核查其作业，确认前不释放可能仍在使用的执行权。[任务取消 L211](../app/core/task_manager.py#L211) · [同步留痕 L418](../app/core/task_manager.py#L418) · [媒体文件清理 L199](../app/core/media.py#L199)

借鉴 vLLM 的按请求 ID 贯通输出端与引擎的 abort 机制，复用现有单 GPU worker 和任务表即可。模型常驻生命周期与单次请求结束分别处理。当前已证实的自锁在磁盘管理器。VRAM、任务和统计锁之间的风险以受控交错测试覆盖，现有代码证据不足以宣称这几把锁已形成确定的死锁环。[vLLM AsyncLLM 引擎](https://docs.vllm.ai/en/stable/api/vllm/v1/engine/async_llm/) · [VRAM 执行锁 L447](../app/core/vram_manager.py#L447)

## 5. Phase 1-3 六模型适配与公网准入

### No.A-5 各模型的热加载、进度和中断契约

**MiniMax-H3。** 保留本地无头 ComfyUI `127.0.0.1:8188`、固定 fl2va 五件套及 ≥36 GiB 启用 `--highvram` 的现有卡型策略。L4 继续禁用该开关。冷入 RAM 通过同一 Comfy 进程内的受管加载接口创建可供后续图复用的 CPU 权重对象，按 UNET、文本编码、视频/音频 VAE、LoRA 核对清单。对 mmap 权重验证页实际驻留和复用，给出峰值预算。GPU 激活显式迁移这些句柄，对本次工作流的必需组件逐项核验。优先验证上游加载接口，必要时用小型适配节点暴露组件字节与设备。若固定版本无法提供纯 CPU 入驻或目标卡无法同时驻留必需组件，提前返回明确的能力/容量原因。保留音频开启与关闭两条验收路径。[卡型策略 L192](../app/services/minimax_h3.py#L192) · [预热 L304](../app/services/minimax_h3.py#L304) · [复用 L388](../app/services/minimax_h3.py#L388) · [真实工作流 L713](../app/services/minimax_h3.py#L713)

当前一步预热含 `VAEDecode`。若 L4 最终触发回迁且探针报告低于 3 GiB，激活的同步路径会走 `500 preload_verify_failed`，异步操作会记失败。视频完成后出现同一情形，下一请求会被 409 拦截。反过来，保留池或其他模型占用还可能掩盖回迁。用实测组件位置回答两次就绪问题，复用历史成功或重复相同预热图都不能构成证据。渲染使用进程内网的 `/ws?clientId=…`，提交时绑定同一客户端与返回的 `prompt_id`。显示执行节点、采样 `value/max`、缓存命中和解码/封装心跳。断线按 prompt 查询队列及历史。取消时按 ID 删除待执行项，运行项优先用部署版本支持的定向中断。仅有全局中断时，在独占 Comfy 执行权并确认当前 ID 的情况下发送。暖机超时、历史轮询失败、取消转码都要核对目标已停止。[渲染后复探 L815](../app/services/minimax_h3.py#L815) · [ComfyUI 消息](https://docs.comfy.org/development/comfyui-server/comms_messages) · [服务路由](https://docs.comfy.org/development/comfyui-server/comms_routes) · [上游模型管理](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy/model_management.py)

**FLUX.3 Klein。** 保留根目录 `model.safetensors`、`ae.safetensors`、内置 VAE 转换、移除 `prompt_upsampler` 及 L4 的 `enable_auto_cpu_offload`。Diffusers v0.42.0 的 `ComponentsManager` 有启用和解除接口，解除时对管理的组件卸载并移除钩子。其作用域是该管理器的组件，但会和其他引擎竞争同一张卡。每轮启用、解除、迁移后枚举 transformer、VAE、text encoder 的 device、dtype、字节数和 hook 数，验证未残留和未重读盘。为真实 denoise 循环接入步数与取消。该版本的 ModularPipeline 可忽略未知输入，FLUX.3 denoise 循环不能仅靠传入 `callback_on_step_end` 保证回调触发。通过最短采样校验回调次数，去掉捕获所有 `TypeError` 后降级重跑的路径。[本地装配 L216](../app/services/flux3_klein.py#L216) · [回调 L419](../app/services/flux3_klein.py#L419) · [上游 ComponentsManager](https://github.com/huggingface/diffusers/blob/v0.42.0/src/diffusers/modular_pipelines/components_manager.py) · [ModularPipeline 输入处理](https://github.com/huggingface/diffusers/blob/v0.42.0/src/diffusers/modular_pipelines/modular_pipeline.py) · [FLUX.3 去噪实现](https://github.com/huggingface/diffusers/blob/v0.42.0/src/diffusers/modular_pipelines/flux3/denoise.py)

**L4 的产品决策。** 默认严格执行方案 A。只装好 offload hooks、权重仍在 CPU 或分散在 CPU/GPU 时，界面显示组件分布和原因，推理返回 409。H3 实际回迁也按同一原则处理。因此某些配置在 L4 上可能无法以严格模式运行。若未来希望明确允许“混合卸载推理”，需另行确认契约、单独能力字段和显式用户选择。当前放行指标只计算严格模式。不能为提高 L4 成功率调低探针阈值或修改方案 A 的默认语义。

**Qwen3-ASR 与 Qwen3-Aligner。** 两者继续归属 `/content/asr_venv/bin/python` 的 Python 3.12 常驻守护进程。权重注册按模型、权重版本、实例代次，生成参数归请求持有。若上游参数只在包装器上有属性，在串行执行域内临时设值并在 `finally` 恢复。普通 ASR 只需 ASR。`with_timestamps=true` 或 SRT/VTT 同时要求显存中的 ASR 和 Aligner，入口先校验。复用同一受管对齐实例，取消按任务释放借用引用。必要时将识别和对齐拆为两个共享权重的阶段。独立对齐保留官方 11 语言校验和原词顺序，时间戳路径明确检查所选语言的对齐能力。迁移失败返回错误，热路径中禁止 `from_pretrained` 兜底。守护进程每条消息在独立作用域结束，释放上次 `model`、`aligner`、结果和临时张量引用，再从模型实际设备和参数字节上报状态。[客户端探针 L81](../app/services/qwen3_asr_client.py#L81) · [迁移回退 L233](../app/workers/asr_daemon.py#L233) · [命令循环 L340](../app/workers/asr_daemon.py#L340) · [Qwen3-ASR 上游实现](https://github.com/QwenLM/Qwen3-ASR/blob/main/qwen_asr/inference/qwen3_asr.py)

守护进程使用独立控制通道和持续读取响应的分发器，定义请求、进度、取消收到、执行停止和探针消息，均带 `request_id`。握手、读响应与心跳有各自期限。ASR 分块和生成步、Aligner 音频窗口之间读取取消事件，分块记录原始时间偏移、重叠去重及段落边界。如果上游长调用不提供可中断点，先评估同一 3.12 入口监管的模型专属常驻子进程，采用 `spawn` 并在子进程内初始化 CUDA。此备选会增加上下文显存，需测量后启用。强制恢复只作用于目标模型，重新探测并等待手动加载。共享守护进程中禁止用杀整个进程实现单任务取消。[阻塞握手 L174](../app/services/qwen3_asr_client.py#L174) · [读响应 L213](../app/services/qwen3_asr_client.py#L213) · [共享进程卸载 L299](../app/services/qwen3_asr_client.py#L299)

**Hy-MT3。** 为单条长文本区分 tokenization、prefill、decode，展示已生成 token、上限和批次项。上限只表示预算，提前 EOS 时直接完成。预填充期间提供独立心跳。验证 `StoppingCriteria` 生效，挂接失败时报告能力错误。中断后退出 `generate` 的作用域，清理中间张量及 KV cache 引用。以连续取消后的 idle allocated、reserved 和 RSS 与热身基线比较。静态代码不足以认定永久 KV 泄漏。迁移半途失败时逐层核对设备，避免根据旧 `_device` 跳过回滚。验收覆盖单条/批量、术语表、上下文与 plain/srt/json/html/markdown 结构锁定。[设备迁移 L110](../app/services/hy_mt3.py#L110) · [生成与中断 L288](../app/services/hy_mt3.py#L288) · [逐条生成 L343](../app/services/hy_mt3.py#L343)

**BS-RoFormer。** 保留固定 ckpt/yaml 和 `inspect.signature` 参数过滤，对决定设备的必需能力另做验证。上游 audio-separator v0.28.0 的构造器不接收 `use_cpu`，会自行选设备。应在构建权重前走经验证的纯 CPU 初始化路径。若无法提供该保证，返回能力错误。分离权重身份、每次分离的 MDXC 设置和导出设置。按上游实际读取位置配置 `overlap`、窗口及 batch。确认底层实例已采用请求值，导出器独立处理 wav/mp3/m4a、码率、采样率和输出 stem。只有手动生命周期操作可构建模型，不能用改写默认签名掩盖上次自定义设置。MDXC 窗口迭代报告已处理样本数并检测停止，转码也登记可中断的子进程。以重叠拼接边界和双 stem 长度验证音频质量。[设备 L140](../app/services/bs_roformer.py#L140) · [签名 L189](../app/services/bs_roformer.py#L189) · [分离入口 L272](../app/services/bs_roformer.py#L272) · [上游 Separator](https://github.com/nomadkaraoke/python-audio-separator/blob/v0.28.0/audio_separator/separator/separator.py) · [MDXC 实现](https://github.com/nomadkaraoke/python-audio-separator/blob/v0.28.0/audio_separator/separator/architectures/mdxc_separator.py)

### No.A-6 公网鉴权与产物链接

- 公网启动前由部署方提供独立随机管理凭据，轮换曾写入前端、日志或链接的旧凭据。管理操作使用请求头或受保护会话。浏览器静态包与隧道启动输出无需携带管理密钥。对外只保留最小健康信号，模型清单、进程和任务详情按权限读取。
- 为图片、音视频预览签发短时、限资源与方法的只读凭证，允许相同文件的合法 Range 播放。过期可通过已认证的任务详情刷新。轮询链接使用同源会话、认证请求头或等价的限作用域读取能力。生成绝对 URL 时只使用配置的公网源或来自受信代理的转发信息，日志和历史脱敏。
- 更新控制台、REST 使用方式与入口校验后再切换部署。用测试凭据验证匿名、过期、已轮换和只读访问的拒绝路径，及合法的视频拖动、跨刷新预览。已公开的全权密钥不能作为兼容回退。[认证 L29](../app/auth.py#L29) · [代理 URL L46](../app/auth.py#L46) · [生成链接 L59](../app/auth.py#L59)

## 6. Phase 2-1 至 2-3 传输、控制台与运维

### Phase 2-1 / No.B-1 大文件传输、续传与原子发布

**选型建议。** 保留 FUSE 作为无需额外凭据的传输后端。取得 Drive 只读授权时，先用成熟的 rclone Drive 后端建立吞吐和重试基准。大文件跨取消/进程重启续传作为硬条件，任何后端都要通过同一套故障测试。若固定版本 rclone 的局部文件无法可靠跨进程复用，针对大二进制权重采用 Drive API v3 Range 加本地分块日志。Drive 已挂载不能推导出网关已取得 Drive API 授权。传输始终由用户手动发起。

| 候选 | 在 Colab 中的用途与成本 | 采用条件 |
| --- | --- | --- |
| FUSE 流式复制 | 接入成本低，保留现有目录。4 个文件级 worker、8 MiB 缓冲在单个 21 GB 文件上只有一条顺序读流。多模型还会争用 FUSE。 | 作为普适后端。实现文件内续传、完整性、分块停滞观测。不预设加线程就会更快。[复制循环 L462](../app/core/model_cache.py#L462) · [工作线程 L488](../app/core/model_cache.py#L488) |
| rclone Drive → local | 可复用远端 API、成熟重试/限流、支持后端上的多流下载及本地作业控制。固定版本，RC 若启用限本机且受保护。 | 源只读、目标为本地暂存区。对单大文件、多小文件分别验证并发、取消和重启恢复语义。上游作业停止本身不证明下次能复用部分文件。[多流传输](https://rclone.org/docs/#multi-thread-transfers) · [作业控制](https://rclone.org/rc/#job-stop) |
| Drive API v3 Range | 对二进制文件分段读取，应用可绑定文件版本、控制每段重试和持久化已完成区间。维护 OAuth、配额、令牌刷新及恢复逻辑，成本中高。 | 适合经验证的 10 GB 以上瓶颈，及明确要求大文件跨进程续传的部署。按文件能力选择版本标识和可用摘要。[下载与 Range](https://developers.google.com/workspace/drive/api/guides/manage-downloads) · [Files 元数据](https://developers.google.com/workspace/drive/api/reference/rest/v3/files) |
| aria2、Hub 传输与本地复制优化 | aria2 有持久化控制文件，需额外处理 Drive 身份、版本与 URL 有效期。Hugging Face 的旧 `hf_transfer` 已弃用，Hub 的 Xet 传输与本项目既定 Drive 源不同。`sendfile` 与页缓存可降低部分本机复制开销，无法解决上游限流、版本和恢复。 | 不作为默认依赖。仅在相同数据、授权和完整性条件下有实际收益时引入。[aria2 控制文件](https://aria2.github.io/manual/en/html/aria2c.html#control-file) · [Hugging Face Hub 环境变量](https://huggingface.co/docs/huggingface_hub/en/package_reference/environment_variables) |

1. **枚举和版本。** 按模型固定清单或完整目录清单枚举。缺文件、异常中断或不可读时保留未就绪。Drive API 对普通权重记录 `fileId`、修订号或版本、大小、修改时间及上游可提供的 MD5/SHA 摘要。可读取固定修订时绑定该修订，其他情况在复制前后核对版本。FUSE 优先使用可信发布清单。缺少清单且无法固定源版本时，在显式拉取中独立复读源摘要并与本地成品比较，遇到变化中止发布和旧断点复用。额外读源的耗时计入传输报告。手动检查发现新版本时标记“可更新”，既有驻留模型由用户择时卸下和替换。
2. **并发和断点。** 起始实验设置为全局 4 个传输流，跨模型公平共享。小文件按文件并发。大于 256 MiB 的二进制文件试验 32/64 MiB 分段与 2/4 路并发，这些是基准参数。对 Range 响应检查 206、`Content-Range`、实际字节数和文件身份。若服务器返回整个文件、版本变化或范围无效，禁止把该响应拼进已有分段。FUSE 采用已验证偏移顺序恢复，必要时从上个完整块重读。
3. **持久化和重试。** 临时文件与目标位于同一 SSD 文件系统，逐段检查长度/摘要，数据持久化后再提交断点日志。恢复只复用版本相符且复核通过的区间。对 429、可重试的配额错误和暂时性 5xx 做指数退避加抖动，遵循 `Retry-After` 并设置次数和累计时限。权限不足明确返回。请求有首字节、空闲和总期限。FUSE 阻塞读取在独立可监管的传输进程中执行。内核读尚未退出时报告“等待 I/O 停止”并持有租约。
4. **发布和旧缓存。** 文件校验期保留暂存状态，最终校验期望长度及可获得的权威摘要。发布前写持久化标记、占用整模型租约。同文件系统内逐文件原子替换并同步目录，最后提交整模型清单，移除标记。读取方要求清单已提交且无未完成发布。进程中断时按日志完成或回退，无法证明完整时封闭入口。基线旧缓存先复核，可复用的完好文件无需重新下载。取消保留已核验分块，清理则按用户指定范围删除。
5. **进度。** 区分扫描、下载、退避、校验和发布。返回总文件数/已完成、已收字节、已核验持久化字节、总字节、近期有效 MB/s、ETA、最后活动时间、当前文件和重试原因。速率只计本次新增有效字节。暂停/停滞后显示 0 或未知，ETA 允许为空。容量未探明时显示阶段和文件数，100% 只在整模型发布成功后出现。跨重启的累计进度与本次传输速率分别展示。

### Phase 2-2 / No.B-2 刷新恢复、实时进度与隧道时限

- 建立一份可重建的活动任务视图。页面启动、切换模型、标签页回到前台和网络恢复时，并行读取健康/资源操作、模型清单及服务端全部活动任务。现有任务列表只支持一个状态且最多 200 条，补充 `active=true` 与稳定游标，避免用最近一页历史推断队列。按 `task_id` 建索引，按 `model_id` 分组。同模型有多任务时可选择，默认显示正在执行者或最早待执行者。已选 ID 可保存在客户端，服务端结果决定状态。某一查询失败时其他面板继续更新并显示最后观测时间。过期响应不能覆盖更新的序号。[任务列表 L224](../app/routers/system.py#L224)
- 总览与工作台依据同一容量/驻留快照决定按钮，任务队列与详情共用同一任务记录、轮询器和停止动作。已有队列及弹窗提供停止入口。本项把它们与工作台、跨标签恢复打通。失败的磁盘卡片保留重试和清理。重复点击、取消中、探针过期、网络断开、服务重启要有不同文案和可用操作。保留详情弹窗键盘行为、受控视频播放及转义后的 Markdown JSON 展示。[资源刷新 L536](../app/static/app.js#L536) · [队列停止 L3455](../app/static/app.js#L3455) · [详情 L3565](../app/static/app.js#L3565) · [弹窗 L291](../app/static/index.html#L291) · [样式 L812](../app/static/styles.css#L812)
- 对外默认沿用受保护的 2 秒短轮询，从受理至结束靠操作/任务 ID 串联。工作台五个可选同步模型显式 `sync:false`，H3 保持异步。资源操作 `async_mode:true` 快速返回。上传本身可能占用连接，受理耗时从请求体接收完毕计。大上传单独记录用时。项目按 100 秒代理请求预算设计，长任务不占长 HTTP 响应。提交可附幂等键。同身份、端点和请求内容的网络重试只返回原任务，键相同而输入不同则拒绝。
- 引擎内部可用 WebSocket 或 IPC 主动报进度。面向浏览器保留轮询降级。已部署的 Quick Tunnel 不支持 SSE，浏览器 SSE 仅在确认支持的部署上作为增强。每条事件含任务/操作 ID、递增序号、阶段、已完成/总单位和心跳。能计量的用字节、组件、采样步、token 或音频时长。无法给出分母的阶段显示耗时和最后心跳。长内核只承诺引擎到达安全点后的响应时间。[控制台请求默认值 L72](../app/static/app.js#L72) · [Cloudflare Quick Tunnels 限制](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
- 同一网关进程内，F5 或新标签立即由服务端恢复。网关进程重启时，如需恢复历史和查找不确定作业，在本地 SSD 用小型 SQLite/WAL 保存任务、终态和启动代次，先核对引擎状态。确认已中断的旧作业按 v1 记 `failed` 并给出 `gateway_restarted`。禁止自动重跑。Colab 虚拟机被回收会同时丢失本地账本和断点，界面应展示新实例。保留用户已导出的 Drive 产物，不宣称支持跨虚拟机续传。[v1 任务枚举 L179](../app/schemas/common.py#L179) · [SQLite WAL](https://www.sqlite.org/wal.html)

### Phase 2-3 / No.B-3 远程进程归属、隧道就绪和依赖版本

1. Shell 和 PowerShell 入口调用同一份远端生命周期逻辑。启动网关、Comfy、ASR、隧道时记录 boot ID、PID、创建时间、PGID、端口和提交号。按需要以独立 session 管理子树，并登记 ffmpeg 等派生进程。清理前核对进程身份，停止派工并给出排空期限，只向确认归属的进程组发 TERM。超时复核存活成员后才发 KILL 并等待回收。`pkill -f` 虽排除自己，仍按完整命令行匹配，可能匹配调用它的包装进程或相似命令。[Shell L303](../scripts/colab_remote.sh#L303) · [PowerShell L458](../scripts/colab_remote.ps1#L458) · [Linux pgrep/pkill 手册](https://man7.org/linux/man-pages/man1/pgrep.1.html)
2. 拉起前检查监听端口及所有者。陌生占用则报告并停止该次部署。网关启动以“新 PID 存活 + 本地健康接口返回预期 boot ID/提交号”为准。隧道再验证进程存活、当前代次 URL 和公网最小健康响应与本地一致。有界重试带退避。名称解析失败、进程早退、源站未就绪分别报告。诊断输出只打印必要信息，CLI 分列 `drive_ready` 与 `local_disk_ready`。[Shell 本地检查 L344](../scripts/colab_remote.sh#L344) · [PowerShell 本地检查 L499](../scripts/colab_remote.ps1#L499)
3. 记录主环境 Python、PyTorch/CUDA、Diffusers、Transformers、audio-separator、3.12 环境的 qwen-asr、ComfyUI commit、rclone/cloudflared 版本及卡型。锁定已通过矩阵的组合。升级先跑探针、回调、CPU 构建和中断能力测试。上游动态接口用窄适配器包住，为 IDE/静态检查提供清晰类型。运行时仍验证真实能力。单机保留轻量 worker 和本地存储，无需引入分布式队列。[依赖 L12](../requirements.txt#L12) · [独立环境安装 L66](../scripts/setup_colab.sh#L66)

## 7. 云端实机验收清单

先在本地可控夹具验证接口、并发交错、磁盘故障恢复和 UI 状态，再进行经用户确认的 Colab 实机验收。云端使用专用测试缓存和只读源。涉及版本替换、进程故障、满盘和异常端口的用例使用隔离夹具。记录卡型/实际可见 GiB、系统 RAM、可用 SSD、软件版本、模型清单摘要与 boot ID。L4 22.5 GB 优先暴露预算和回迁问题，A100 40/80 GB 与 G4 96 GB 分别记录。未取得的卡型保持“待测”。

| 用例 | 触发与观测 | 预期结果 / 验收证据 |
| --- | --- | --- |
| No.C-1 首批回归 | 六模型分别从工作台提交，模拟受理、HTTP 错误和网络错误。对未运行及已结束的磁盘操作重复取消，同时查询 health/models。 | 有效点击恰发一个请求，失败后可重试。所有取消快速返回，后台状态读写持续工作。保存请求次数、按钮状态和超时检测结果。 |
| No.C-2 四级守门 | 对六模型依次在只有 Drive、只有 SSD、只有 RAM、已在 VRAM 时调用资源 API 和推理 API。使用缺分片、异常链接、替代挂载和源不可达夹具。缓存已验证后追踪热路径的权重文件打开。 | 每一级返回对应结果。未就绪异步请求也立即 409、零引擎调用，依赖详情可读。源不可达时仍能从有效 SSD 入驻，加载和推理没有 Drive 权重读。所有清理目标均在本地受管范围。 |
| No.C-3 传输吞吐 | 同账号/源版本、同卡/时段轮换测 H3 约 21 GB 单文件、FLUX 10 GB 以上大文件、约 72/78 文件目录。分别测试现有 FUSE、改进 FUSE、获授权的 rclone/API。冷/热数据分记，每种条件建议至少 3 次。 | 报告总墙钟时间、有效 MB/s 中位数及范围、最长停滞、CPU/RSS、API 请求/重试数和最终摘要。有效吞吐以最终有效数据量除以总墙钟时间计。达到可靠性门槛后再按实际收益选择默认后端，不能从静态检查宣称固定倍速。 |
| No.C-4 大文件恢复与发布 | 在传输 25%/75%、最后一块、校验和多文件发布阶段分别取消或停止测试传输进程。模拟范围退化为整文件响应、同名同大小替换、短读、限流和空间不足。并发启动拉取/加载/清理。 | 版本不变时复用已提交有效块，重传量不超过未提交/损坏区间及在途分块。版本变更不能混拼。最终摘要一致，完整发布前始终不能加载。空间和租约无双花，删除失败可见，源文件清单与摘要不变。 |
| No.C-5 多模型和 OOM | 按各卡可用容量手动放入若干模型。模拟 RAM 或 VRAM 不足、部分层迁移失败、回滚失败、探针超时及旧响应晚到。测试默认退回内存以及显式完整卸载。 | 无数量上限或自动腾退。错误含占用者、需求/可用量和下一操作。邻居实例代次及物理位置不变。成功态有组件证据。未知态阻止推理，旧快照不会覆盖新状态。采集进程 PSS、设备总量与各引擎 allocated/reserved。 |
| No.C-6 H3 | L4、≥36 GiB 卡分别做纯 RAM 入驻、显存激活、有/无音频短视频和连续第二条请求。记录 UNET、两个 VAE、编码器和 LoRA。采样、解码、封装时分别取消，模拟一次进度连接中断。 | CPU 入驻没有模型权重的 CUDA 临时峰值，L4 不启用 highvram。激活后及视频后探针与组件一致。若发生回迁，下一次立即 409 并解释原因。进度归属正确，取消后自己的 prompt、转码和半成品收束，下一任务可正常运行。 |
| No.C-7 FLUX | 在 L4 动态卸载和可全驻留的大卡上分别做 RAM → 激活 → RAM → 再激活十轮，另保留一个容量允许的邻居。跑一张及多张图，在相同步数触发取消。验证非默认序列长度与固定 seed。 | 真实采样步回调次数可核查，取消后没有第二次整图重跑。组件设备和 hook 数可还原，未从盘重载、邻居未动。同条件空闲占用无持续上升趋势。L4 混合状态的请求遵守严格门槛。 |
| No.C-8 ASR / Aligner | 单独预载 ASR，提交普通文本、时间戳、SRT/VTT。再手动预载 Aligner，改变 `max_new_tokens`/batch、切换格式。分别对长识别和长对齐点停止，再使用另一个模型。覆盖允许及不支持的语言。 | 缺对齐器按依赖 409。就绪后权重构造次数恒定，始终只持一个 Aligner，实例代次及另一模型设备稳定。合法对齐保留原词和顺序、时间戳单调且跨块连续。只为目标请求写入取消，守护进程心跳和后续任务正常。 |
| No.C-9 Hy-MT3 / BS | Hy 运行单条长文本、批量及五种结构格式，在 prefill/decode 分别取消。BS 纯 CPU 入驻，依次用默认 WAV、MP3/非默认 overlap、退回再激活后恢复默认。在分离/转码分别停止。 | Hy 报计数或阶段心跳、格式和术语正确。多次取消后 idle allocated 无持续增长。BS 构造时无 GPU 权重峰值，热路径权重构造计数不增，真实输出格式、码率、时长、stem 和窗口配置符合请求，无公开残片。 |
| No.C-10 并发与终态 | 交错运行长推理、同步 REST、异步排队、资源迁移。在排队、等计算权、执行与最后一次检查后分别取消，重复取消并让旧回调迟到。 | 等待者可立刻摘除、引擎执行数为零。同步/异步共享排序，终态只有一次。已接纳取消的作业未发布成功产物，队列和详情一致。引擎确认停止后才交接下一任务，没有残留临时输入或孤儿进程。 |
| No.C-11 四个界面与隧道 | 跨过项目 100 秒时限运行长任务，在总览、工作台、任务队列、详情间切换。F5、新标签、短暂断网、同模型两个任务、单个状态接口失败分别验证，再从恢复的界面停止。 | 磁盘、资源及全部活动推理都按 ID 恢复。相邻任务进度互不覆盖。失败卡有恢复操作。短请求保持可响应，上传/排队/推理时长分开。观测停止按钮、重连时间、任务唯一数和公共网关返回码。 |
| No.C-12 运维和鉴权 | 在获准的测试实例上覆盖正常启动、同机重启、外来监听者、旧隧道日志、隧道早退。分别使用有效、过期、只读测试凭据验证管理与产物请求，测试视频 Range 和刷新链接。 | 本地及公网回报同一新 boot ID，旧服务组已退场，无遗留 CUDA 进程或重复隧道。外来进程不受影响，错误可诊断。静态包、日志、产物与轮询 URL 无全权凭据，受权预览和 REST 客户端正常。 |

**建议起测目标。** 这些数值是拟验收目标，尚无实机测量结果。正式统计记录样本数、P50/P95、最大值、卡型和负载。样本不足时列原始值。

| 指标 | 采集边界与判定 |
| --- | --- |
| 短请求和恢复 | 已收完请求体到返回 202/409 的 P95 ≤1 秒。排队取消确认 P95 ≤1 秒且目标引擎调用数为 0。服务端可达后，四个界面在两个 2 秒轮询周期内恢复。 |
| 进度和取消 | 活动操作目标心跳间隔 ≤3 秒。分开记录用户请求 → 受理、受理 → 安全点、引擎确认 → 终态。可中断阶段目标为下一个真实安全点后 2 秒内确认。长内核/阻塞 I/O 单列最长不可抢占区间。显示等待原因且保留执行权。 |
| 驻留与完整性 | 每次手动迁移前后保存目标和邻居的组件摘要、代次、显存及内存。对十轮循环比较热身后的空闲基线和趋势，按卡型记录允许的测量波动。任何隐式权重构造、误卸邻居、假就绪、发布损坏文件或取消后公开残缺产物直接判失败。 |

## 8. 依赖、上线与回退

| 顺序 | 投入与收益 | 交付门槛 |
| --- | --- | --- |
| No.A-1 → No.A-2 | 入口与自锁修复投入低、可快速复验。路径与清单改动投入中等，是后续迁移安全的前提。 | 本地 No.C-1 全过。缺权重夹具逐层拒绝，零隐式下载，旧缓存可显式复核。 |
| No.A-3、No.A-4 → No.A-5 | 资源事务及队列投入中等。H3 纯 CPU、ASR 长调用和 FLUX 采样循环适配成本最高。先实现模拟引擎与能力探测，再逐个接真引擎。 | 本地故障/并发夹具通过，六适配器分别跑 No.C-5 至 No.C-10。有卡型限制即记录为受限能力，未测组合保持待验。 |
| No.A-6 → 公网联调 | 凭据迁移与既有 REST 客户端/视频预览有关，可与引擎适配并行。 | 公网测试前先完成凭据轮换、最小健康检查和本地鉴权回归。通过 No.C-12 的准入部分。 |
| No.B-1、No.B-2、No.B-3 → 发布 | 传输先验证恢复与完整性，再比较收益。控制台先复用轮询。远程生命周期先统一归属，再加强就绪验证。 | 在受支持的卡型上记录 No.C-1 至 No.C-12 和待测项。所有 P0 关闭、六条核心契约逐条有证据才标为通过。公网链路和实际时延须有云端证据。 |

**发布与回退。** 先在本地隔离夹具回归，再在获准的单卡私有测试入口试一个模型、再试共存、最后验证隧道。API 优先添加字段，保留 v1 既有字段、枚举和端点。断点与清单带格式版本。升级期间保留上一份已验证本地清单和可恢复的元数据，确保 SSD 空间能容纳替换。出现异常时停止新的相关操作、收束在途任务、核查权重和进程，再回到已验证的适配器或传输后端。恢复后重新物理验收。公网鉴权、严格四级门槛和完整性检查始终生效。

**第一批实施范围。** No.A-1 涉及工作台提交、失败恢复和磁盘取消锁，验证范围为 No.C-1。完成后可独立审阅，再进入 No.A-2 的存储准入。涉及 L4 混合模式、额外 Drive 授权、Colab 开卡/换卡/停卡的决定在对应步骤单独确认。
