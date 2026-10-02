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

## 验证

交付前核对仓库私有属性、远程地址、两个初始分支与本地提交一致、开发分支 upstream、一致的提交树，以及本地与远程均无待同步提交。通过 GitHub API 读取上传后的 README 与启动文件，并用新的临时 Git 目录取回远程提交验证可拉取。私有核验记录保存在本机 `.local/qa/github-sync-20261002/`，不提交账户数据或访问凭据。

2026-09-10 的构建和验收记录中“无远程”“未上传”描述的是当时状态；本说明记录此次新授权后的远程连接，保留历史记录原文。
