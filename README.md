# Standard Astro 2.0

独立运行的观测宇宙学研究工作台。聊天负责讨论和调用工具；研究任务保存计划、执行步骤、结果与报告，刷新页面后仍可查看。

这是本地 2.0 开发版本，已实现两个明确的研究流程。完整架构计划仍有后续工作；验收情况以[构建记录](V2_BUILD_RECORD.md)为准。

## 打开应用

1. 首次安装或依赖更新后，双击 **Setup.command**。首次安装需要网络，以及 Node.js 22.12+（22 系列）或 24+；Python 方面需要 Python 3 和 `uv`，或独立 Python 3.11。安装脚本只使用本项目的环境。
2. 双击 **Start.command**。启动检查完成后，浏览器会打开 **http://127.0.0.1:5220**。
3. 在应用中注册一个新的本地账户，再打开「研究任务」。旧项目的账户、聊天和密钥不会自动导入。
4. 使用结束后，双击 **Stop.command**。它只停止经过归属核验的本项目服务。关闭浏览器或启动窗口本身不会停止服务。

当前目录已经准备好独立环境时，可直接双击 Start.command。失败原因会保留在终端窗口；端口被占用时，启动器不会终止其他程序。重新安装依赖前先运行 Stop.command。

## 先体验研究任务

- **已发表 H₀ 锚点比较**：对照注册表中的两个已发表结果，保留来源和方法限制。这不是重新测量 H₀。
- **DESI DR2 BAO · ΛCDM**：用随项目保存、经过 SHA-256 校验的测量向量及完整协方差，依次生成限定研究计划、准备似然、执行现有计算、整理证据、检查陈述并生成报告。数据集、模型和样本数固定，随机种子随计划保存。

任务支持计划版本、事件和执行记录，以及取消和失败后重试。重启服务后可以继续尚未领取的步骤；失联执行会明确要求重试。取消请求与确认停止分别显示。

聊天页可以打开关联任务，也可以把最近一条用户消息带到研究计划表单中。保存或运行前仍需检查目标和工作流。历史任务结果只供回看，不会自动充当本轮聊天数值结论的证据。

## 目前的能力边界

- **AI 提供方尚需配置**：在「账户」页面添加自己的 API 密钥后，才能使用相应模型。安装器不购买服务，也不复制旧项目的密钥。上述两个固定研究任务本身不需要付费模型调用。
- **Redis 尚未安装时**：数据库驱动的新研究任务协调器仍可工作；依赖 Redis/Celery 的标准后台任务和重型工作流不可用。若系统已有 `redis-server`，启动器会使用专用端口和目录启动 Redis、Celery worker 及调度器，不借用旧项目的服务。
- **计算完成不等于可发表**：DESI DR2 当前流程保持探索性状态。BAO-only 无法独立确定 H₀；独立链、收敛、有效样本量、先验、系统误差及模型充分性等原有门槛没有降低。事实检查通过，也不能把探索性计算升级成正式结论。
- 正式 Union3 工作流、外部 CMB/Worker 发行、所有聊天工具的统一任务化及任意自动研究计划，不属于已经完成的新任务适配范围。继承的相关模块仍取决于其原有配置和科学门槛。

## 架构

```mermaid
flowchart TD
    UI[聊天 / 研究任务页面] --> API[FastAPI：鉴权与接口]
    API --> CHAT[聊天运行时：显式依赖与共享回复核验]
    API --> TASK[研究协调器：计划、步骤、事件与重试]
    CHAT --> TOOLS[已有科研工具与模型适配]
    TASK --> TOOLS
    TASK --> DB[(本项目数据库)]
    TOOLS --> EVIDENCE[来源、哈希、签名与科学门槛]
    EVIDENCE --> REPORT[结果回看与报告]
    DB --> REPORT
    TOOLS -. 已配置的标准后台任务 .-> WORKER[专用 Redis / Celery / 科学 Worker]
```

采用模块化后端，保留现有科研工具，没有拆成多个远程微服务。任务状态与科研证据资格分别记录，页面不能自行把结果标为通过。

## 文件和设置

| 内容 | 本项目位置 |
| --- | --- |
| 后端独立环境 | `backend/venv/` |
| 前端独立依赖 | `frontend/node_modules/` |
| 数据库、制品、日志和持久密钥 | `.local/runtime/` |
| 本地功能开关 | `.local/runtime/settings.env` |
| 安装缓存 | `.local/setup/` |

Setup.command 首次只补充本地的 `RESEARCH_TASKS_ENABLED=true`；已有设置，包括显式 `false`，都会保留。其他科学功能开关保持原值。修改开关后重新启动应用。运行器不读取旧项目的 `.env`；密钥首次启动时单独生成，以后沿用。

备份本地数据时应连同 `.local/runtime/secrets.json` 保存并妥善保管；不要只复制数据库后重新生成密钥。安装环境不能通过软链接或硬链接借用另一项目的依赖和运行目录。

终端方式与双击入口等价：

```bash
python3 scripts/setup-v2.py --check  # 离线预检，不安装或改设置
python3 scripts/setup-v2.py          # 安装锁定依赖
backend/venv/bin/python scripts/dev-v2.py start
backend/venv/bin/python scripts/dev-v2.py status
backend/venv/bin/python scripts/dev-v2.py stop
```

开发构建：在 `frontend/` 运行 `VITE_API_URL=http://127.0.0.1:8020 npm run build`。启动入口绑定本机；本次交付没有部署到公网。

## 来源与进一步阅读

源码基线固定为 `f1479346a1baf7a10ed7b69e68c95b8c7980681e`。2.0 使用单独的 Git 仓库、环境、端口和运行数据，原项目保持不变。原 [Apache 2.0 LICENSE](LICENSE) 原样保留，依赖与数据继续遵循各自许可。

- [当前架构及尚未实现的范围](docs/V2_ARCHITECTURE.md)
- [本次本地验收与能力边界](docs/V2_ACCEPTANCE.md)
- [依赖安全记录](docs/V2_DEPENDENCY_NOTES.md)
- [完整原始设计提案存档](docs/DESIGN_SOURCE_2026-09-10.md)
- [运行时与聊天边界记录](docs/V2_RUNTIME_PORT_NOTES.md)
- [任务协调器实现记录](docs/V2_TASK_CORE_NOTES.md)
- [科学数据与验证边界](docs/V2_SCIENCE_ASSET_NOTES.md)
- [基线版本的原 README](docs/SOURCE_README.md)：仅供了解继承模块，其部署说明和历史能力陈述不代表 2.0 当前验收状态。
