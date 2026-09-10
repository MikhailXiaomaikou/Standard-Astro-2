# Standard Astro 2.0 本地验收记录

> 本文保留 Alpha 1 的历史验收。原始完整设计的本轮实施与复测另见 [架构完成记录](V2_COMPLETION_RECORD.md)；以下旧测试数量、Redis 缺失和未完成范围不代表当前版本。

版本：`2.0.0-alpha.1`。日期：2026-09-10。目标是可独立运行的本地研究工作台；它实现了新任务架构及两个真实工作流，并非完整原始提案的所有后续阶段。

状态：本地 Alpha 1 验收通过。前端、后端默认完整测试集、两项真实研究流程、重启恢复和独立运行检查已完成。未运行的外部检查与后续架构范围列在本文末尾。

## 交付内容

- 单独的 Git 仓库、Python 环境、前端依赖、数据库、账户、密钥、缓存、运行日志及服务端口。
- 显式运行时依赖、共享回复核验，以及保留证据状态和截断标记的聊天恢复。
- 持久化研究任务、不可变计划版本、步骤、事件和执行关联；支持版本冲突检测、取消、重试和重启后恢复待执行步骤。
- 两个真实工作流：已发表 H₀ 锚点比较；DESI DR2 BAO-only / ΛCDM 六步探索性研究。
- 任务工作台、历史结果、报告查看与下载、聊天关联，以及独立安装/启动/停止入口。

启动方式见 [README](../README.md)。应用地址为 `http://127.0.0.1:5220`，API 为 `http://127.0.0.1:8020`。本次未配置远程仓库、推送代码或部署到公网。

## 验证结果

| 检查 | 本次结果 | 证据位置 |
| --- | --- | --- |
| 完整后端测试与覆盖率 | 4419 通过、8 跳过、0 失败；覆盖率 68.85%，超过原有 55% 门槛 | `.local/qa/accepted-backend-20260910/verification-summary.json` |
| 后端 Ruff 与测试来源对账 | 通过；4427 项执行逐项对应完整选择集，638 个源/测试文件哈希及文件集合不变 | 同上及 `selection-manifest.json` |
| 前端完整测试 | 35 个测试文件、312 项通过 | `.local/qa/frontend-final-tests.log` |
| 前端 lint | 通过 | `.local/qa/frontend-final-lint.log` |
| TypeScript 与生产构建 | 通过；保留现有大型图表分包警告 | `.local/qa/frontend-final-build.log` |
| Playwright 浏览器测试 | 5 项通过，包括刷新、JSON/Markdown 下载内容逐字比较及 390px 适配 | `.local/qa/frontend-final-e2e.log` |
| 任务/报告/旧 jobs 边界 | 38 项 SQLite 针对性检查通过 | [任务实现记录](V2_TASK_CORE_NOTES.md) |
| PostgreSQL 任务并发与报告 | 36 项通过；专用测试集群已停止 | `.local/task-pg-tests/` |
| 原研究规划器/报告回归 | 84 项通过 | [任务实现记录](V2_TASK_CORE_NOTES.md) |
| 实际 HTTP API 与服务重启 | 7 组验收通过，实际六步流程恢复后无重复执行已完成步骤 | `.local/task-api-qa/report.json` |
| SQLite 迁移 | upgrade / downgrade / upgrade、两次 schema drift 检查通过，外键检查无违规 | `.local/qa/full-backend-20260910/migration-status.json`、`migration-postcheck.json` |
| 安装/启动隔离 | 18 项脚本检查、离线环境预检和真实科学库路径检查通过；最终服务已重启 | `.local/qa/scripts-final-tests.log`、`runtime-path-verification-20260910/paths.json` |
| 最终运行实例 | 健康接口返回 2.0.0-alpha.1；允许 5220 页面、拒绝旧 5173 来源；未登录读取任务返回 401 | `.local/qa/live-final-preflight.json` |
| 科学数据及数值审计 | 23 基准通过、0 失败、2 因原功能开关关闭而跳过；34 项注册表与引用传播审计通过 | [科学资产记录](V2_SCIENCE_ASSET_NOTES.md) |

前端构建使用 README 中的准确命令：`VITE_API_URL=http://127.0.0.1:8020 npm run build`。浏览器测试使用仓库支持的 `PLAYWRIGHT_USE_SYSTEM_CHROME=1 npm run test:e2e`，启动独立的 15220 测试服务和临时浏览器配置，接口响应由测试拦截。它不等于真实科学执行验收；真实计算另由实际 API 和应用界面验证。

后端按仓库原 `pytest.ini` 默认选择完整执行，保留 `not integration and not slow`。总收集 4486 项；原标记排除 59 项，包括 44 项仅 integration、14 项仅 slow、1 项两者兼有。三组分别执行其余 4427 项后合并覆盖率，最终仍强制原 55% 门槛。逐项对账仅规范化两个请求体测试在导入时生成的随机 UUID，原始差异保存在汇总中，没有遗漏或重复用例。

8 项跳过分别为：4 项缺 Cobaya BAO 上游数据 checkout、1 项缺 radvel（emcee 已安装）、1 项保持原关闭的 Pantheon18 完整似然开关、1 项未选择会触发 macOS 崩溃诊断文件的真实 SIGSEGV 检查、1 项缺指定 Cobaya 路径下的外部 Pantheon+ 源表。这些均不计为通过；已有子进程异常终止隔离测试正常执行。

最后的启动器库配置修正单独验证了 Astropy、Lightkurve、Dustmaps、Matplotlib、Astroquery 和 requests 的实际路径/凭据处理，保留原 HOME，且未发送网络请求。后端源码在全量运行期间保持冻结。

## 实际界面验收

在 2.0 的新本地测试账户中完成了注册、保存计划、运行、刷新、历史版本查看、报告阅读与任务关联聊天。测试账户与密钥只保存在忽略的本地验收目录，未提交到 Git。

- DESI DR2 任务先保存五步旧计划，再保存并执行六步新计划。两个版本保留各自的步骤、种子、输出与报告。新报告包含真实研究计划、BAO 探针、注册数据来源和原科学门槛，没有把已完成似然配置误列为计算失败。
- 已发表锚点比较实际返回 Planck 2018 的 `67.36 ± 0.54` 和 SH0ES 2022 的 `73.04 ± 1.04`；页面明确这些是注册表中的已发表值，并非新测量。
- 已确认结果展示失败时移除缓存结果及下载入口；账户权限失效时清除详情；切换任务保留侧栏分页；旧账户的延迟响应不能改动新账户导航。这些竞态均有回归测试。
- 手动浏览器插件的下载事件等待曾超时，未计为通过；下载内容由上述 Playwright 测试验证。

## 保留的科学边界

DESI DR2 路径使用原测量向量、完整协方差与现有重要性采样计算，仍为 `EXPLORATORY`，任务层 `publication_ready=false`。BAO-only 不能独立确定 H₀。重要性样本不能冒充四条独立链，也不能补齐原收敛、有效样本量、模型充分性与人工核验条件。

历史结果为只读记录，不能自动成为新一轮聊天的数值证据。范围陈述的事实检查通过，不会把整个研究升级为可发表结果。独立 Union3 数值对照保持 `WITHHELD`，未宣称完成新的正式 Worker 审核链。

## 未验证与剩余范围

- 尚未配置用户自己的模型提供方密钥，因此没有进行真实模型对话或新版自然语言科研能力评测。旧项目的 Daily/Weekly 成绩不作为本次通过证据，也未宣称修复其已有模型评测失败。
- Redis 未安装。新数据库任务协调器可以运行；依赖 Redis/Celery 的继承后台任务不可用。完整外部 CMB 采样和正式 Union3 Worker 任务适配未在本版完成。
- 原项目的所有聊天工具、jobs、审计和工作区尚未全部统一接入新任务模型；任意自动研究规划属于后续工作，详见 [当前架构](V2_ARCHITECTURE.md)。
- npm 兼容补丁更新已消除 3 条 high 包记录；仍有 4 条包记录，属于两条未解决的安全公告链。详见 [依赖安全记录](V2_DEPENDENCY_NOTES.md)。本次不宣称零漏洞或公网生产环境就绪。

## 来源与复核

源码基线为 `f1479346a1baf7a10ed7b69e68c95b8c7980681e`。独立仓库没有 remote、alternates 或共享 worktree；原 README 与 Apache 2.0 LICENSE 按基线原样保留。未导入旧账户、凭据、数据库、已签名证据或运行结果。

私人运行数据与完整日志位于 `.local/`，由 Git 忽略。源码本身包含两项新固定流程所需的数据；额外完整科研回归输入的来源、哈希和重新准备方法见 [科学资产记录](V2_SCIENCE_ASSET_NOTES.md)。
