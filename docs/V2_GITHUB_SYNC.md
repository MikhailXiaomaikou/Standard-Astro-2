# Standard Astro 2.0：GitHub 同步

2026-10-02，用户授权将独立 2.0 项目上传到 GitHub 并建立同步。目标为 [MikhailXiaomaikou/Standard-Astro-2](https://github.com/MikhailXiaomaikou/Standard-Astro-2)，私有仓库，保留现有提交历史。旧 `Standard-Astro` 仓库不作为写入目标。

## 分支与远程

- 远程名称：`origin`。
- 远程地址：`https://github.com/MikhailXiaomaikou/Standard-Astro-2.git`。
- 初始默认分支：`main`，首次上传时与已交付的本地版本及本次同步说明一致。
- 当前本地开发分支：`codex/standard-astro-2`，跟踪 `origin/codex/standard-astro-2`，首次与 `main` 相同。
- 后续开发提交推到同名开发分支；更新已有 `main` 仍走审查和明确的合并授权。

从这个项目目录执行：

```bash
git status -sb
git fetch origin
git pull --ff-only
# 完成修改、检查并提交后：
git push
```

`pull --ff-only` 在本地与远程分叉时停止，不覆盖本地修改。遇到冲突应先核对双方改动，不强制覆盖历史。GitHub 同步保存已提交的文件；本地编辑文件本身不会自动上传。没有设置定时任务、后台自动提交或自动推送。

## 保存的内容和运行边界

上传内容为 Git 跟踪的源码、文档、固定科研数据及提交历史。`.local/`、本地账户与数据库、运行密钥、安装环境、依赖目录和私有 QA 输出继续受现有忽略规则保护。GitHub 不能代替这些本地数据的备份。

新仓库的 GitHub Actions 暂未启用。源码保留原来的 12 份工作流，其中包含定时科研、模型调用、镜像发布和部署操作；本次只是建立代码同步，没有配置这些云端运行环境或复制旧仓库 secrets。以后启用 CI／定时科研前，应核对新仓库的运行条件、授权和原验收门槛。未运行的 GitHub 检查不计为通过，本轮没有改低门槛或删除测试。

应用仍通过本地 `Start.command` 启动。上传 GitHub 不等于部署网站；`127.0.0.1:5220` 仍是本机地址。本次只增加同步说明与远程配置，不改变应用代码；既有科学能力和未验证条件继续以 [Alpha 2 验收报告](V2_COMPLETION_ACCEPTANCE_2026-09-10.md)为准，其测试日期与提交不能当作本次重新运行的结果。

## 仪器状态（2026-12-03 通过 GitHub API 核对；会变化，引用前请重新核对）

“仪器”指 `CLAUDE.md` 的 Instrument-first 规则所依赖的云端检查：每个 PR 的 `CI`、每日的 `Daily`（含盲测 B/C 组与 hard F 组）和每周的 `Weekly Scientific Validation`。它们目前没有在这个仓库运行：

- 仓库一共只有 10 次工作流运行，全部发生在 2026-10-07，全部在 `codex/newton-sfr-integration` 分支上（3 次 `pull_request`，7 次手动 `workflow_dispatch`）。从未出现过 `schedule` 触发的 Daily 或 Weekly，此后也没有任何运行。
- PR #3 和 #5 合并进 `main` 时，合并的提交上没有任何 check run。
- `main` 不是受保护分支：合并不要求任何检查或评审。
- Daily 的盲测任务还需要仓库变量 `DAILY_BLIND_ENABLED=true` 和模型密钥；缺少时，新增的 `blind-tests-not-run` 任务会在运行摘要里写明“Blind groups B/C/hard-F were NOT run”，避免把跳过看成通过。
- Dependabot alerts 处于关闭状态，仓库从未收到过 Dependabot PR。
- 本次无法读取的设置：Actions 当前是否启用、仓库变量、Environments。

含义：在仪器恢复之前，本地检查是唯一证据（聚焦测试、后端全量测试、前端检查、benchmarks、registry 与 citation 审计）。`gh run list` 为空表示“没有运行”，不表示“通过”。在这种状态下完成的合并不能声称符合 Instrument-first，应在合并记录里写明；规则本身没有放宽。

恢复仪器只能由仓库所有者在 GitHub Settings 里完成：

1. Actions → General：允许运行 Actions，并确认 Daily、Weekly 已启用且从 `main` 定时触发。
2. Branches：保护 `main`，要求 `CI` 的各个任务通过并要求评审。rulesets API 目前返回 “Upgrade to GitHub Pro or make this repository public”，可能需要调整套餐或仓库可见性。
3. Secrets and variables → Actions：设置变量 `DAILY_BLIND_ENABLED=true`，并添加 `DEEPSEEK_API_KEY`（或 `PLATFORM_DEEPSEEK_API_KEY`）或 `ANTHROPIC_API_KEY`。
4. Code security：启用 dependency graph 和 Dependabot alerts。
5. Environments：触发任何 `foundry-*` 工作流之前，按 [Foundry 发布与激活手册](runbooks/FOUNDRY_RELEASE_AND_ACTIVATION.zh-CN.md) 创建对应 Environment，限制为 `main`，并配置评审人和密钥。

另外两点：由工作流自身的 `GITHUB_TOKEN` 创建的 PR 不会触发 `CI`，需要人工关闭再重新打开（或推送一次提交）后等待检查；本文上面“GitHub Actions 暂未启用”描述的是 2026-10-02 的状态，2026-10-07 之后的情况以本节为准。

## 验证

交付前核对仓库私有属性、远程地址、两个初始分支与本地提交一致、开发分支 upstream、一致的提交树，以及本地与远程均无待同步提交。通过 GitHub API 读取上传后的 README 与启动文件，并用新的临时 Git 目录取回远程提交验证可拉取。私有核验记录保存在本机 `.local/qa/github-sync-20261002/`，不提交账户数据或访问凭据。

2026-09-10 的构建和验收记录中“无远程”“未上传”描述的是当时状态；本说明记录此次新授权后的远程连接，保留历史记录原文。
