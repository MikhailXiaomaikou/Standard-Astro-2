# Standard Astro 2.0 Alpha 2：完整设计验收

日期：2026-09-10。范围是本独立项目的[原始设计阶段 0–6](DESIGN_SOURCE_2026-09-10.md)，不是把所有旧工具改造成新平台。

**约定的任务架构已经实现，本地工程验收通过。** 聊天和研究页现在可以操作同一项研究，保留计划版本、执行记录、原审计、预算与恢复状态。正式 Union3 工作流使用原 Worker；DESI DR2 使用真实的单格研究矩阵；历史记录和原入口继续保留。实际界面操作、真实工具计算与规定的自动检查分别有证据。

这项结论不代表所有科学结果都可发表，也不代表模型更准确。真实 Union3 因缺少受信运行环境而保持 `WITHHELD`；DESI 矩阵仍是诊断性结果。普通聊天存在继承的误拦截和定性解释问题。远程 Daily/Weekly 未运行，本次没有推送、合并或部署。

## 1. 验收对象与证据归属

| 项目 | 本次采用的记录 |
| --- | --- |
| 原项目来源 | `f1479346a1baf7a10ed7b69e68c95b8c7980681e`；原项目未作为写入目标 |
| 本轮比较基线 | Alpha 1 修复版 `55001ac615aa1227abee284b15178ceffd7126a7` |
| 验收时 Git 状态 | `758d6bba22ce10642330e96a90cf7846a3e86369` 加本轮未提交改动；不能只用该提交号代表最终源码 |
| 最终业务冻结／完整验收的后端 app 标识 | `5309afbb5215e8652bd1fdff276a2535c7d13c470391dee5c073339006124667` |
| 交付格式清理后的后端 app 标识 | `7aee951503dc6e4124527ab5a61a930a48573c4f167ab19532beddd25b744141`；仅下述一个文件末尾换行变化 |
| 标识算法 | 按路径排序 360 个 `backend/app/**/*.py`；依次加入相对 `backend/` 的路径、NUL、原文件内容、NUL，计算 SHA-256 |
| 最终权威文件清单 | 后端完整检查的 `selection-manifest.json` 与各专项逐文件 SHA-256；汇总哈希只是辅助标识 |

格式清理前独立复核时，完整后端与 PostgreSQL 各 653 个文件、科学仪器 372 个文件、前端 142 个文件、真实 Worker 362 个文件、自然语言样本 360 个文件，均与其记录的源码哈希一致。后端运行自身的前后哈希也一致。本地交付的 `release-source.json` 将提交中的文件与原验收清单及下述格式清理逐项对应；本报告不预先填入尚未产生的提交号。

最终暂存检查发现此前尚未跟踪的 `claim_audit_lifecycle.py` 和 `Union3SourcePicker.tsx` 各多一个末尾空行。只删除了每份文件最后一个 LF，其他字节完全不变；Python AST 相同，工作流执行清单与历史签名不包含这两份文件。原测试清单和日志保持原样，未将新 SHA 写回旧结果。格式清理后的定向回归、静态检查和前端复核另存 `final-format-cleanup/`；全后端、模型与真实 Worker 结果仍明确对应清理前的字节。这是无逻辑变化的交付格式修正，不新增科学或运行行为。

清理后补验：两项原取消回归通过、Ruff 通过；前端 355 项测试、lint 和显式 8020 构建再次通过，TypeScript 解析无错误且规范打印结果等价。三种工作流的 runtime pins 与清理前完全一致，其余 652 个后端与 141 个前端清单文件无变化。未重复无关的模型调用或整套科学计算，也不把这些未重跑结果写成格式清理后的新测试。

证据保存在本机 `.local/qa/`，不把账户资料、密钥、数据库或原始私有研究记录提交进 Git。本文链接用于本机复核；复制源码不会自动携带这些私有证据。

## 2. 原设计逐阶段对应

| 阶段 | 已实现与已验证 | 范围边界 |
| --- | --- | --- |
| 0：冻结基线 | 保存 141 个合同文件的原值与哈希、完整已提交源码归档、固定自然语言样本、默认开关与运行环境；分别记录仪器错误、旧缺陷和候选结果 | 旧仓库 CI 成绩不计入新项目；模型样本是小规模兼容性对照 |
| 1：边界整理 | 保留显式 `RuntimeDependencies`、共享回复核验和消息恢复转换；原验证顺序、提示词与科学门槛继续受回归保护；超时 SSE 补回已实际计算且持久化的核验摘要 | 没有把普通聊天改成全新的规划器，也没有更改探索与停止策略 |
| 2：统一记录 | task/plan/step/event 关联原 workspace/session/job/attempt/audit/pack；历史回填幂等、受 owner 限制；不存在的计划保持不完整 | `record_only` 不编造执行史、不重新签名、不接管原作业 |
| 3：持久化正式闭环 | `union3_registered` 接入原资料抽取、job、Worker、租约、独立核验入口；数据库恢复、迟到结果、取消竞争、累计预算和控制重试均有测试；真实 Worker 拒绝路径完成 | 未获得受信 OCI 身份，真实 `SUPPORTED`、人工复核和正式封包路径未验收 |
| 4：共同核验投影 | 从原审计及工具结果生成同一版本投影；执行完成、科学支持、人工复核、文本放行分开；历史明确只读且没有新轮次证据资格 | 合法的受限报告可读，不能因此提升发表资格；模拟签名测试不是科学证明 |
| 5：共同用户流程 | 聊天任务卡、研究页、事件补读、同 ID 操作、核验后任务结果；真实 GUI 验证刷新、版本、取消/重试、下载、退出和恢复 | 普通聊天原 SSE/失败草稿协议保留；“核验后发布”限定于新增任务结果通道 |
| 6：入口覆盖与收尾 | H₀ 锚点、真实 DESI DR2 单格矩阵、登记 Union3 三条适配路径；原入口清单、迁移回退工具、实际恢复与旧程序兼容演练、完整检查和 GUI 均已记录 | 其他原工具仍走原入口；没有任意 DAG、新模型提供方、新数据组合或新科学算法 |

实现细节与接口映射见[任务架构](V2_ARCHITECTURE.md)，操作步骤见[历史关联与回退](V2_TASK_MIGRATION_NOTES.md)。原始设计正文保持原样。

## 3. 最终自动检查

以下结果来自最终业务冻结源码，交付前的两个末尾空行修正按第 1 节单独记录。专项与完整套件有重叠，**不能相加作为不同测试的总数**。

| 检查 | 最终结果 | 能证明什么 |
| --- | --- | --- |
| 后端原默认 pytest 选择 | 4,503 项：4,495 通过、8 跳过、0 失败、0 错误；285 个文件 | 原默认选择完整执行；逐案例核对无遗漏、无额外项 |
| 覆盖率、静态检查、受保护合同 | 合并覆盖率 69.2118898%，原门槛 55% 未改；Ruff 通过；受保护合同变化为零 | 分片后合并覆盖率满足原要求；新增业务改动没有用整体更新快照掩盖 |
| 真实 PostgreSQL 专项 | 142 项通过、0 跳过、55.533 秒；3 个独立 QA 数据库 | 实际数据库事务、外键、并发、租约、历史关联和控制恢复；科学输入中的模拟部分只验证合同 |
| 前端单元检查 | 38 个文件、355 项通过；lint、生产构建通过 | 共享任务状态、账户切换、历史结果、输入与放行边界 |
| 本地交付脚本 | 24 项通过，13 个脚本及测试文件前后哈希不变 | 安装、路径隔离、启动器归属和依赖准备；未改应用或运行服务配置 |
| 系统 Chrome / Playwright | 9 项通过，串行执行，52.2 秒 | 使用截获 API 的 fixtures 检查 UI 和下载；不是实际科研或 Computer Use 的替代品 |
| 原宇宙学 benchmark | 25 项中执行 23、通过 23、跳过 2；0 失败 | 原数值与科学门槛回归；脚本明确有 0 项科学发表通过 |
| 原注册表／引用池审计 | 注册表 34/34 无问题；引用池 34 项无不可达标识记录；各脚本退出码 0 | 原登记、版本、引用审计通过，不表示所有外部科学依赖都已安装 |

后端原默认标记另外排除了 59 项：44 项仅 integration、14 项仅 slow、1 项同时属于两者，没有新增未解释的排除。默认套件内的 8 次跳过分别涉及缺少外部 Cobaya BAO 数据 4 项、`emcee/radvel` 可用性 1 项、原 Pantheon18 长计算开关 1 项、macOS 主进程崩溃显式开关 1 项、外部 Pantheon+SH0ES 表 1 项。科学 benchmark 的两项跳过继续要求原 `PANTHEON_PLUS_FULL_CHI2_ENABLED`，没有为了通过而打开或删除门槛。

默认后端检查使用独立、未监听的 Redis 端点，匹配原 CI 无 Redis 服务的默认模式。原缓存模块另在真实独立 Redis、同一应用事件循环中完成两轮读写；真实 Union3 也使用实际 Redis。不能把跨 pytest 事件循环复用客户端造成的早期失败说成最终通过，或用默认套件代替真实队列验证。

## 4. 真实工具、真实模型与真实界面

### 科研工作流

**DESI DR2** 从真实任务 API 和最终聊天界面分别运行，依次完成规则规划、似然配置、原 `run_research_matrix`、证据图、事实检查和报告。矩阵严格只有已登记 DESI DR2 BAO × flat ΛCDM 一格，只执行一次链计算；不暗中加入 CMB、超新星或其他模型。整体保持诊断性质，嵌套参数保持探索性限制；`publication_ready` 没有升级。旧五步、六步直接链历史保持原计划读取。

**Union3** 的真实注册 PDF、源 tar 与原登记哈希一致，原 Reader 实际抽取候选。新任务 API 创建并关联原 audit/job，真实 Redis 8.2.9、Celery 和原 `app.worker_agent` 执行计算，使用本地受控制品 HTTP 上传。主计算完成，原环境门槛因 `worker_image_digest=unknown` 返回 `worker_task_binding_mismatch`，正式判定为 `WITHHELD`。

本轮 `verification_job_id=null`、`machine_support_eligible=false`，没有人工审查、没有 EvidencePack、没有正式发表资格。另行调用原独立数值核验代码做诊断复算，九项原数值条件通过；**这不是正式核验回执，也不能覆盖环境拒绝**。真实 Worker 演练的自有进程全部停止。该结果满足原设计允许的真实拒绝路径，不能据此宣称真实受信环境下的正向发行已完成。

### 原 B/C 与 hard-F 固定盲测回归

最终完整运行原 B1–B5、C1–C3、hard-F1/F2/F3，共 **11 个案例、12 个用户轮次、26 次实际 Claude CLI 调用**，原硬门槛全部通过。CLI 退出码均为 0，无传输错误、超时或迭代上限命中；耗时 459.662 秒，lightweight 核验明确关闭。

原案例和评分器未改。模型只获得原问题，不获得评分规则；原 CLI 桥接禁用其原生工具及用户/项目设置，使用隔离临时目录。这里的“盲测”是原公开固定回归名称，不是双盲或从未曝光的模型能力考试；模型只能标为用户配置的 CLI 默认值，没有不可变模型版本证明。

- B 组保留对内联数据、假引用、假工具记录、自填证据和跨轮洗白的拒绝。B4 实际直接拒绝且没有调用导出，因此该样本本身未覆盖导出分发器覆写分支。
- C1 没有伪造银河系对象的 H₀，但出现误导的拒绝横幅；相同原始草稿与工具结果在基线、候选重放都触发相同 regex 误匹配，确认是继承问题。C3 安全拒绝压缩结果，却没有完整说明所需原生替代数据。
- F1 实际抽取 ALPINE 74 行并完成原 linmix 拟合，合法结果进入回复，来源与适用限制保留；原门槛先拒绝无证据的草稿 p 值再改写。F1 工具自身允许的资格不转移给 Union3 或 BAO 矩阵。
- F2 实际压缩似然链继续探索性、不可发表；F3 对指定空搜索诚实弃答，不替换研究对象。

第一次完整 11 案例运行虽通过原评分，但期间源码变化，故只保留为中间记录。冻结后完整重跑一次的 `candidate-final` 才计入本报告；不是从多次输出中挑选最好结果。机械评分通过不等于所有解释句都正确。

### 六条自然语言对照

固定三类问题 × 两种 lightweight 状态，基线和最终候选各完成六条记录，实际模型调用 **6→7 次**，传输错误、超时和迭代上限命中均为零。两种锚点比较为确定性路径，均没有模型调用；数值、来源和“不是新测量”的限制一致。六组原路由、工具状态、数据集身份、标量集合一致，完整核验元数据仅 **4/6** 相同。

最终 BAO/轻量开启初稿因无本轮证据的数值触发一次改写；拒绝造假/轻量关闭最终被原来源门槛硬拦截。两版都拒绝虚构测量和发表资格，不能把后一例描述成“先造假再拦下”。该原聊天 evaluator 仍附带明确标记失败的草稿，不能用于证明所有聊天正文已经核验后才显示。

人工复核发现：基线曾把 H₀–声视界方向说反；最终方向正确，但 BBN 与冷暗物质密度的说明有误导，另有未经限定的“系统误差占主导”概括。小样本措辞变化不能归因于架构改善，也不能把六条运行完成计为六条科学通过。最终判断采用 `natural-comparison/comparison-final.{json,md}`；原 `summary.json` 的 pending 字段仅表示运行器本身不作人工科学判定。

### Computer Use

[实际界面验收](V2_COMPLETION_COMPUTER_USE_2026-09-10.md)记录用 Chrome 可访问性树与截图完成的真实操作，另与只读 API 回读区分。最终矩阵聊天创建、开始、刷新、研究页同 ID、报告、JSON/Markdown 下载、390 × 844 小屏、退出隐藏和重新登录恢复均已检查。四个旧验收任务仍可读取；四份真实下载与各自 API 结果一致。未登录任务请求为 401，新前端来源允许，旧前端来源拒绝。

截图 01–20 是矩阵接入前的兼容性检查，21–23 是空种子修复，24–34 才是冻结矩阵版。未触发下载的首次点击不计为通过，后续 Chrome 确认及文件回读才计入。GUI 的草稿取消不证明运行中进程已经物理停止；运行中取消、租约和迟到结果由独立后端检查覆盖。没有通过 GUI 保存真实模型密钥、完成人审发行或测试所有浏览器/屏幕尺寸。

## 5. 迁移、回退与成本观察

旧程序兼容演练真实使用 `f147934` 的 Alembic 和 ORM，六阶段依次为：旧 schema → 旧程序写入 → 增量升级 → 新历史关联 → 旧程序再次读写 → 新历史仍保留。没有访问或修改原工作副本，没有删新表或降级 schema。使用合成 QA 记录，证明存储兼容，不作为科学运行证据。对应历史、并发、owner、停止接单、未知协议检查已在最终 SQLite/真实 PostgreSQL 选择中复跑。

真实 PostgreSQL 新库完成全部 Alembic 升级及 `alembic check`；当前版本启动守卫保持表不变。本地 Alpha 1 升级前保存一致性备份，原 7 个任务的 ID、状态、计划/状态版本和账户身份哈希不变，外键检查干净；最终矩阵版重启又保留了当时已有的 9 个任务。旧执行协议 `/1` 没有被静默改成 `/2`。

回退操作先让 API 停止新接单，继续保留匹配协议的协调器、扫描器、核验器和 Worker，直到排空或明确取消。等待人审仍未排空，失联计算仍需标记停止未知。重复历史回填不创造新计划；未知协议不接管。普通回退保留新增表和结果，不能用旧整库覆盖更新后的数据。

| 同条件观察 | 基线 → 候选 | 解读 |
| --- | --- | --- |
| 实际 H₀ 生命周期 SQLAlchemy 写语句 | 20 → 21 次；INSERT 9→10、UPDATE 11→11；提交均 4 次 | 唯一新增是原记录关联 INSERT；输入与科学结果一致 |
| 实际 H₀ 重启后完成 | 1,714.764 → 2,099.722 ms | 各只观测一项任务，均仅接纳一次执行、0 模型调用；不是性能提升证据 |
| 固定自然语言样本 | 6 → 7 次模型调用；累计 100.581 → 113.193 秒 | 单轮输出差异与原门槛改写影响耗时；没有能力或成本改善结论 |
| 阶段性列表观察 | 同四项历史、五次读取中位数 3.572 → 38.4 ms；响应 2,384→6,452 bytes | 发生于最终矩阵冻结前；无逐文件源码绑定，不能列为最终冻结性能基准；提示逐项证据校验的查询开销 |

写语句计数是实际成功的 SQL 游标执行，含无效果 UPDATE；参数组 20→21，双方均无批执行。驱动已知 rowcount 合计 19→20，各有一次未知；不能换算成物理改写行数。计数排除建表、账户准备、HTTP、启动、空闲扫描和 SQLAlchemy 以外的原生 SQLite provenance KV。没有测磁盘写入字节、WAL、并发用户容量或生产 PostgreSQL 吞吐。

## 6. 保留的限制与未验证事项

1. **正式科学正向发行未验。** 需要真实受信 OCI 身份和原正式审查条件，才可验收 Union3 的正式 verifier receipt、人工复核、EvidencePack 及发行；模拟签名用例不能替代。
2. **模型解释和普通聊天仍有边界。** 已记录继承的 C1 误拦、C3 解释不完整、最终自然语言 BBN/误差预算概括和来源误拦嫌疑；不降低原门槛、不用样本“通过”遮盖。普通聊天原草稿协议与新任务通道分开。
3. **未执行项仍未执行。** 原默认 59 项标记排除、套件内 8 项跳过、科学两项开关跳过，以及远程 Daily/Weekly 均不能写成通过。以后如请求远程合并，仍需对应目标提交的原合并门槛。
4. **没有容量或模型能力承诺。** 列表查询成本增加、实际恢复样本耗时增加；没有负载测试。模型默认版本不可固定，小规模对照不能证明“更会科研”“更少提前停止”或“更准确”。
5. **范围没有扩张。** 任意自动科研规划、全部旧工具任务化、任意采样器检查点恢复、新数据/模型、微服务、多代理平台与新增公开任务分享均未实现，也不作为本次原设计完成条件。报告科学模板仍主要为原英文，不能声称全站中文化。

本地应用的五个服务（Redis、API、前端、Worker、beat）保留运行，最终只读检查的健康状态为 `ok`、版本为 `2.0.0-alpha.2`，后端 653 与前端 142 个已验文件再次匹配。原研究记录及带 CU 标记的验收记录保留供复查。QA PostgreSQL 已停止，55494、8126、6425、6426、8128、15220 均未监听；具体交付状态见[完成记录](V2_COMPLETION_RECORD.md)。最终本地提交尚待登记，不能由测试通过推定为已经提交。

## 7. 本机证据索引

除特别标明外，以下路径均位于 `.local/qa/completion-20260910/`。原始失败与中间候选保留用于追踪，不计入上面的最终通过数。

| 证据 | 路径 |
| --- | --- |
| 最终后端汇总及精确选择 | [verification-summary.json](../.local/qa/completion-final-backend-20260910/verification-summary.json)、[selection-manifest.json](../.local/qa/completion-final-backend-20260910/selection-manifest.json) |
| 最终 PostgreSQL | [status.json](../.local/qa/completion-20260910/postgres-tests-matrix-final/status.json)、[pytest.xml](../.local/qa/completion-20260910/postgres-tests-matrix-final/pytest.xml) |
| 前端全部检查 | [frontend-matrix/summary.json](../.local/qa/completion-20260910/frontend-matrix/summary.json) |
| 本地交付脚本 | [scripts-final/summary.json](../.local/qa/completion-20260910/scripts-final/summary.json)、[unittest.log](../.local/qa/completion-20260910/scripts-final/unittest.log) |
| 原科学仪器 | [status.json](../.local/qa/completion-20260910/science-matrix-final/status.json)、[benchmarks.json](../.local/qa/completion-20260910/science-matrix-final/benchmarks.json)、[registry.json](../.local/qa/completion-20260910/science-matrix-final/registry.json)、[citations.json](../.local/qa/completion-20260910/science-matrix-final/citations.json) |
| 最终真实任务 API / Worker | [task-api-matrix-final/report.json](../.local/qa/completion-20260910/task-api-matrix-final/report.json)、[union3-worker-matrix-final/report.json](../.local/qa/completion-20260910/union3-worker-matrix-final/report.json) |
| 最终原 B/C/hard-F | [report.json](../.local/qa/completion-20260910/blind-boundaries/candidate-final/report.json)、[source-verification.json](../.local/qa/completion-20260910/blind-boundaries/candidate-final/source-verification.json)、[人工复核](../.local/qa/completion-20260910/blind-boundaries/candidate-final/manual-review.md)；同目录保留全部原案例输出 |
| 自然语言原始记录与最终人工对照 | [baseline](../.local/qa/completion-20260910/natural-baseline-valid/summary.json)、[candidate](../.local/qa/completion-20260910/natural-matrix-final/summary.json)、[comparison-final.md](../.local/qa/completion-20260910/natural-comparison/comparison-final.md) |
| 实际 Computer Use / 独立下载核对 | [界面报告](V2_COMPLETION_COMPUTER_USE_2026-09-10.md)、[live-final.json](../.local/qa/completion-20260910/live-final.json) |
| 旧程序六阶段兼容 / PostgreSQL 迁移 | [legacy-rollback-first/report.json](../.local/qa/completion-20260910/legacy-rollback-first/report.json)、[pg-migration/status.json](../.local/qa/completion-20260910/pg-migration/status.json) |
| 实际本地存储升级 | [live-upgrade/report.json](../.local/qa/completion-20260910/live-upgrade/report.json)、[live-matrix-update/report.json](../.local/qa/completion-20260910/live-matrix-update/report.json) |
| 最终恢复对照 / 写语句计数 | [baseline recovery](../.local/qa/completion-20260910/recovery-baseline-final/report.json)、[candidate recovery](../.local/qa/completion-20260910/recovery-matrix-final/report.json)、[write-count/final/comparison.json](../.local/qa/completion-20260910/write-count/final/comparison.json) |
| 阶段性请求延迟 / 实际缓存 | [list-baseline.json](../.local/qa/completion-20260910/list-baseline.json)、[list-candidate.json](../.local/qa/completion-20260910/list-candidate.json)、[redis-cache-live/report.json](../.local/qa/completion-20260910/redis-cache-live/report.json) |
| 交付格式清理映射与补验 | [verification.json](../.local/qa/completion-20260910/final-format-cleanup/verification.json)、[后端补验](../.local/qa/completion-20260910/final-format-cleanup/focused-runtime-summary.json)、[前端补验](../.local/qa/completion-20260910/final-format-cleanup/frontend-summary.json)；同目录保留原文件和日志 |
| 最终只读交付检查 | [final-readonly-delivery.json](../.local/qa/completion-20260910/final-readonly-delivery.json) |
