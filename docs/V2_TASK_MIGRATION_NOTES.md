# 历史关联与回退

这组工具只操作本独立项目指定的数据库；不导入原项目的账户或运行数据。历史关联不产生科学主张，也不重新签署旧结果。

## 历史关联

使用项目的 `backend/venv/bin/python scripts/migrate-v2-tasks.py`，通过环境变量 `V2_TASK_MIGRATION_DATABASE_URL` 指定数据库。仅接受本项目 `.local` 下既有 SQLite 文件，或本机名称以 `standard_astro_v2` 开头的 PostgreSQL 库。

`backfill --owner UUID --job JOB_ID` 默认只检查。增加 `--apply` 才追加索引，需要记录总开关开启。省略 `--job` 会检查该账户已有的所有 job；可以重复指定 job，也可以安全重跑。每个已成功关联的谱系单独提交；后续遇到坏记录不会擦除前面的关联。

关联依据是原始 job 的 owner/session/workspace，以及既有 audit 的 child jobs/verifier、attempt 和 evidence pack。缺失、跨账户或多义关系拒绝关联。没有旧计划就保留 `record_only`、`legacy-record/1` 和 `current_plan_version=0`，不从聊天文本推造计划或预算。新事件时间表示关联发生的时间。已经被执行任务持有的 job 复用原任务，避免出现第二个执行者。

选择本机实际 `astro2.db` 时，工具只读取同项目启动器的既有配置和私有身份，不产生新密钥。其他 QA 数据库使用显式测试环境。工具不打印密钥、数据库密码或源结果。

## 应用回退

1. 保存数据库和本次代码/配置版本。不要执行 Alembic downgrade，也不要以旧备份覆盖当前历史。
2. 关闭 `RESEARCH_TASKS_INTAKE_ENABLED` 并让正在接单的 API 实例实际应用该设置；保持总开关与 `RESEARCH_TASKS_EXECUTION_ENABLED` 开启。仅修改文件而不让进程应用，不算完成停止接单。
3. 运行 `inventory` 检查当前库的在途任务、执行协议及协调器配置。等待人审的任务也未排空，后续审核仍需要匹配版本完成协调。它提供数据库/配置快照，不宣称检查过运行进程的实际环境。保留对应版本的协调器、扫描器、Worker 和核验器，直到排空或经原协议取消。
4. 未知协议不得被当前协调器接管，也不得简单改写为新协议。需要保留能处理它的版本，或者明确完成取消/协议不可用处置并保留全部历史。
5. 排空后可切回兼容的应用读取路径；新增表和索引保留。`record_only` 的旧后台作业仍由原执行器处理。

`scripts/drill-v2-task-rollback.py --output .local/qa/一个新目录` 提取本仓库 `f147934` 原模型和 Alembic，在全新的 QA 库实际运行旧程序写入→升级→新历史关联→旧程序再次读写→新记录保留。报告保存源文件哈希和各阶段日志。该演练证明持久化兼容，不代替 Worker 科学验收；使用的测试记录也不作为科学证据。

自动回归位于 `backend/tests/test_v2_task_migration_drill.py`，覆盖关联幂等、并发、跨账户、缺失计划、原状态不变、停止接单后的排空，以及未知协议拒绝执行。PostgreSQL 复跑使用专门的 `V2_MIGRATION_TEST_DATABASE_URL`，数据库名称须以 `standard_astro_v2_migration_test` 开头。
