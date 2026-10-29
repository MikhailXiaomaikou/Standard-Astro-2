# Standard Astro 2.0：任务架构

本说明对应独立项目的 Alpha 2 完整设计实施。源码基线为 `f147934`，本轮比较基线为 Alpha 1 修复版 `55001ac`。通过项及环境限制见[最终验收](V2_COMPLETION_ACCEPTANCE_2026-09-10.md)，过程见[完成记录](V2_COMPLETION_RECORD.md)，原始约束见[完整设计](DESIGN_SOURCE_2026-09-10.md)。

## 最简单的理解

聊天和研究页是同一本研究记录的两个入口。服务器保存每次计划、执行和核验，科研工具计算，原有审计决定结果能支持什么。换页面、刷新或重启，都依据数据库中同一个任务继续查看。

```mermaid
flowchart TD
    Chat[聊天任务卡] --> Shared[共享任务组件与事件补读]
    Page[研究任务页] --> Shared
    Shared --> API[账户范围内的任务 API]
    API --> Task[协调器：命令、版本与累计预算]
    Task --> DB[(任务 / 计划 / 步骤 / 事件 / 原记录关联)]
    Task --> Inline[H₀ 与 DESI 适配器]
    Task --> Formal[Union3 正式适配器]
    Inline --> Tools[现有科研工具与数据注册表]
    Formal --> Audit[原 ClaimAudit 与 ResearchJob]
    Audit --> Worker[原 Worker 签名与 attempt 租约]
    Worker --> Verify[原独立核验 / 人工复核 / EvidencePack]
    Tools --> Projection[共享科学状态与文本放行投影]
    Verify --> Projection
    DB --> Projection
    Projection --> Shared
    Plain[普通聊天 HTTP / SSE] --> Runtime[原 agent runtime 与共享回复核验]
    Runtime --> Tools
```

保留 FastAPI 模块化后端、React/TypeScript 前端、数据库与现有 Worker。任务层不建立第二套科学判据或 Worker 租约。普通问答保留现有轻路径。

## 模块与原系统的对应

| 模块 | 职责 | 原系统关系 |
| --- | --- | --- |
| `api/research_tasks.py` | 鉴权、严格输入、版本冲突、任务接口 | chat/jobs/audits/workspaces 原接口继续保留 |
| `research_tasks/coordinator.py` | 原子命令、计划、事件、持久扫描 | 统一生命周期，不接管未知执行协议 |
| `research_tasks/workflows.py` | H₀ / DESI 固定步骤、输入和环境绑定 | 调用原工具分发器和科研服务 |
| `research_tasks/formal.py` | 关联原审计、job、attempt 并协调状态 | 原 Union3 创建、重试、取消、核验保留原职责 |
| `research_tasks/budgets.py` | 累计尝试与耗时，Worker 领取前准入 | 原单次计算时限与自动重试上限仍生效 |
| `research_tasks/control.py` | 核验与封包的累计次数、退避、租约和确认丢失恢复 | 包住原控制入口，原服务决定科学结论；同事务保存恢复标记 |
| `research_tasks/projection.py` | 从原工具或审计生成共享展示 | 不混淆科学计算、事实检查和人工复核 |
| `research_tasks/legacy_records.py` | 按可证明的 owner/session/workspace/job/audit 关联历史 | 只读索引，不编造计划，不启动旧 job |
| `research_tasks/schema.py`、Alembic | 保留 ID 的增量迁移 | 本地未登记 Alembic 的旧 SQLite 调用同一迁移实现 |
| `useResearchTask`、共享 Task 组件 | 两个入口同 ID 操作、状态重读、事件补读、结果放行 | 普通聊天协议及消息核验/截断元数据保持兼容 |
| 本地启动器 | 项目环境、数据库、缓存、Redis/Celery、进程归属 | 不借用原项目账户、密钥、依赖或服务 |

## 任务覆盖和保留入口

| 路径 | 新任务覆盖 | 科学范围与原入口 |
| --- | --- | --- |
| 已发表 H₀ 锚点比较 | 计划、执行、版本、结果和聊天卡 | 原锚点比较模式；不重新测量 H₀ |
| DESI DR2 BAO-only / ΛCDM | 规则规划 → 似然配置 → 单格研究矩阵 → 证据图 → 事实检查 → 报告 | 原矩阵入口执行一次已登记 BAO-only/ΛCDM 计算；旧直接链计划保留 |
| 已登记 Union3 | 工作区 Reader 候选 → 原审计/job → 原 Worker → 原核验/复核/证据包 | 独立开关，仅接受原注册流程；证据不足仍 WITHHELD |
| 星系绝对星等–SFR（上传星表） | 上传 CSV（SDSS/MPA-JHU 或自带绝对星等）→ 单一分析工具 → 证据图 → 事实检查 → 报告 | 本科学期项目适配（2026-10-02）；工具只由任务层调用、聊天模型不可见；无 K 改正、星等限制样本，始终探索性且 `publication_ready=false` |
| 原 jobs / audits | 可重复关联为 `record_only` 历史任务 | 原执行器继续拥有原工作，不自动重跑或增加科学资格 |
| 普通聊天、其他工具、CMB/其他正式流程 | 保留原入口与配置 | 尚未成为新任务适配器，不声称所有工具已任务化 |

聊天入口接受用户检查后的严格参数，服务器按既有规则形成计划。目标正文不是可执行程序；`plan_research_program` 不改称模型原创假设。任意自然语言规划、动态工具、任意 DAG、新数据和新科学方法不属于原设计的完成条件。

新 DESI 计划的矩阵只接受同计划已验签的规划结果，并严格限定为一个 DESI DR2、平直 ΛCDM、BAO 格子。它直接调用原 `run_research_matrix`，保留原种子、采样量及限制，只进行一次实际链计算。矩阵整体的诊断性质与单格的探索性后验分开显示；不会把嵌套结果伪装成独立签名的另一项工具运行。旧五步和六步直接链计划继续按原记录读取，未完成的旧计划不会在重启后被自动改成矩阵。

## 数据和接口合同

`ResearchTask` 保存 owner、可选 workspace/session、工作流、当前状态版本、协议、累计预算和待处理原因。`ResearchTaskPlan` 保存不可变输入、哈希、运行环境和父版本；参数变化创建新计划。`ResearchTaskStep` 保存依赖顺序及接受的结果。`ResearchTaskExecutionRef` 关联真实 job、原 Worker attempt、前一次执行和结果处置。`ResearchTaskEvent` 与状态同事务提交。`ResearchTaskRecordLink` 对原记录建立唯一关联。

新增执行使用 `standard-astro-task/2`，旧 Alpha 1 保留版本 1，历史回填使用 `legacy-record/1`、`record_only`、计划版本 0。未知协议不得被当前版本接管；历史不完整就显示不完整，不从聊天文本补造执行史。

| `/api/research/tasks` 下的接口 | 语义 |
| --- | --- |
| `POST /` | owner 范围内幂等创建；同键不同内容冲突 |
| `GET /`、`GET /{id}` | 分页、状态/工作区/会话筛选、共享投影 |
| `POST /{id}/plans` | `expected_version` 加严格参数；活动计划不可原地改写 |
| `POST /{id}/start`、`cancel`、`retry` | 版本校验命令；重试不携带新参数 |
| `GET /{id}/events?after_seq=…` | 已提交事件补读，每页最多 500 条 |
| `GET /{id}/result?plan_version=…` | 固定计划的核验后结果和原记录引用 |

任务、事件、原记录及下载受现有账户和所有权规则约束。新任务接口不新增公开分享；原聊天分享继续走其原授权与撤销机制。

## 执行、科学支持与文本放行

| 维度 | 代表字段或值 | 含义 |
| --- | --- | --- |
| 执行 | draft / queued / running / waiting_for_input / completed / failed / cancel_requested / cancelled | 研究进行到哪一步 |
| 科学支持 | 原工具 exploratory/partial 或原审计 WITHHELD/SUPPORTED 等 | 能支持什么，依据哪项原记录 |
| 复核与发行 | machine_support_eligible、review_status、reproduction_ready、publication_ready | 独立显示原门槛，不从“完成”推导 |
| 正式文本 | pending / released / withheld | 固定计划的结果是否核验并可供阅读 |

经过核验的受限结论可以阅读；可阅读不等于可发表。事实检查的通过不能为整项研究增加资格。Inline 流程放行前检查完整依赖、输入、制品、签名及最终报告。正式流程直接投影原审计，未经核验的 Worker 正文不进入任务正式结果。

历史结果始终返回 `read_only=true`、`new_turn_claim_trust=false`。跨页面查看不构成新轮次证据绑定，本轮主张仍须经过原受信任工具路径。

## 恢复、预算与迁移

数据库保存待执行工作，队列只传原 job/控制任务通知；丢通知由扫描补发，重复投递不能重复接纳结果。原 Worker 继续独占 attempt/租约分配，任务层保存引用。过期或被替代的执行者不能覆盖当前结果。

取消请求与物理停止确认分别保存；失联不等于已经停止。重试可复用已完成且证据完整的前置步骤，不承诺任意采样器内部检查点恢复。

尝试和耗时跨重试、跨计划版本累计。固定任务适配器没有模型调用，其模型/令牌预算与用量据实为零，不能据此推断普通聊天没有模型费用。Inline 沿用每步 240 秒和原重试限额；Union3 仍受原 Worker 每 job 上限及正式计算时限约束，再限制任务累计消耗。

正式核验与封包各最多接纳六次控制尝试，对应原先的一次执行和五次重试；保留 15、30、60、120、240 秒退避。人工等待不消耗计算时间。已提交的真实回执或封包可以恢复丢失的控制确认，恢复前仍执行原签名和制品检查；原服务拒绝封包时保留 WITHHELD，不自动无限重试。预算接口仅展示公开累计量，不暴露内部控制令牌。

总开关仍是 `RESEARCH_TASKS_ENABLED`。记录、执行接管、停止新接单分别控制，正式 Union3 另有默认关闭开关。关闭接单后需保留匹配协议的协调器、Worker 和核验器完成排空；停掉全部服务不算排空。操作见[历史关联与回退](V2_TASK_MIGRATION_NOTES.md)。

本地旧 SQLite 升级前保存一致性备份并保留所有 ID 和密钥，已有 Alembic 版本的数据库执行正式升级。日常应用回退保留新增表与历史，不用旧整库覆盖已有新结果的数据。

## 验收和维护边界

源码合同、规定测试、PostgreSQL 竞争、真实依赖、真实科学输入、原拒绝门槛、模型调用分层和实际 GUI 分别验收。SQLite、模拟 Worker、单元测试只说明各自覆盖范围。正式环境身份、人工复核及证据包发行不能用本机假身份替代。

沿 task → plan/step → job → attempt → audit → artifact/pack 的关联 ID 排查失败；事件、错误类别、预算和租约处置说明失败原因。完整测试和真实执行证据写入完成记录，Alpha 1 成绩仅保留为历史。架构测试不证明模型更准确，也不支持未经负载测试的容量承诺。

任务列表目前逐项检查原记录与证据链，存在重复查询成本。矩阵接入前的阶段性测量中，本机相同四条历史记录的五次读取中位耗时由 3.572 毫秒增加至 38.4 毫秒，响应由 2,384 增至 6,452 字节；这是小样本本地观察，不是最终冻结版本的性能基准，也不能推导吞吐量。后续可批量预取同页记录并复用单次请求内已验证对象，优化时仍须保留完整的结果放行检查。
