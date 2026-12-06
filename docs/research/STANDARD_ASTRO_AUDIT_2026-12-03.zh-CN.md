# Standard Astro 2.1.1 全项目审计报告

- 日期：2026-12-03
- 对象：`main` 的 `fa69389`（只读审计，没有改动任何受版本控制的文件）
- 修复情况见 `docs/research/STANDARD_ASTRO_AUDIT_FIX_REPORT_2026-12-06.zh-CN.md`，其中的发现编号与本报告一致

## 结论

代码的机械质量是好的，默认配置下的危险面基本关闭。但有三类实质问题需要处理：

1. **反捏造防线对"散文式数字"几乎不设防。** 没有任何工具数据时，把数字写成普通句子就能作为完整回答发出。
2. **度量仪器在本仓库从未运行。** GitHub Actions 未启用，手册规定的合并闸门没有被满足过，盲测也从未在这里跑过。
3. **默认本地配置下有几处数据完整性缺陷。** 删会话会饿死任务队列，切换会话会覆盖聊天记录，研究矩阵会静默丢弃数据集。

本次是只读审计，没有改动任何受版本控制的文件。证据等级标注如下：
- **实测**：我亲自运行复现。
- **读码**：我读代码确认，未执行。
- **子审计**：并行子审计复现，我未重跑。

## 机械检查结果

| 检查 | 结果 |
| --- | --- |
| 后端 ruff | 通过 |
| 后端全量 pytest | 4581 通过，1 失败，11 跳过，59 项被默认排除；覆盖率 68.99%（门槛 55%） |
| 前端 tsc / eslint / Vitest / build | 全部通过（42 个文件，471 个测试） |
| 宇宙学基准 | 25 项：23 通过，0 失败，2 跳过（需 `PANTHEON_PLUS_FULL_CHI2_ENABLED`） |
| 注册表审计 / 引用审计 | 34/34 干净；0 个不可达标识符 |
| pip-audit（`requirements.lock`） | 14 个包共 95 条已知漏洞（pillow 42、pyjwt 15、tornado 10；python-jose 与 ecdsa 无修复版） |
| npm audit | 全量 23 条（5 条 critical）；生产依赖 7 条（axios、react-router 高危；maplibre-gl critical，经 plotly.js 引入） |
| Daily / Weekly 定时运行 | 不存在：本仓库从未有过定时运行 |

唯一的测试失败是 `test_manifest_hashes_artifacts_and_pins_prereg`。原因是我用 uv 建的虚拟环境不带 pip，而脚本内部调用 `pip freeze`；这是环境差异，不是产品缺陷。

## 高优先级发现

### 反捏造防线（默认配置，均为实测）

我用脚本化的模型回复驱动真实的 agent 循环来测试。这证明的是"门放行了什么"，不是"真实模型多常这样写"。

1. **散文数字不算声明。** 零工具回合里，"The Hubble constant is 67.4 and the matter density is 0.315." 原样发出，数值门记为 `skipped_no_data`。对照写法 `H0 = 67.4 ± 0.5 km/s/Mpc` 会被硬拦截，说明门存在但覆盖面太窄。位置：`backend/app/services/claim_validator.py:130`（声明模式表）和 `:2500`（无声明即放行）。
2. **弃权卡可夹带数字。** `<tools_returned_nothing rationale="The Hubble constant is 73.0"/>` 里的数字会显示在"✓ Honest reply — no claims to make"之下，所有门都未运行。标签的大小写或连字符变体、以及 `<thinking>` 块，会把原始标签文本直接泄露给用户。位置：`backend/app/services/agent_runtime/abstention.py:332`。
3. **粘贴的伪造转录可被复述。** 伪造转录中的 71.43，用散文、四舍五入、拼写或换算成 h=0.7143 复述都通过。`backend/app/services/agent_runtime/honesty.py:19` 的数字正则对紧贴单位的 `67.69km/s/Mpc` 提取不到任何数字，所以"非发表级后验数值不得进正文"的门同样可绕。
4. **标识符里的数字被当作证据。** 工具结果含 `planck2018_compressed` 和 `registry_version: "2026-04-30"` 时，"The fit used 2018 supernovae and 12 BAO points" 与 "6.0σ detection" 通过校验。位置：`backend/app/services/claim_validator.py:1575`。
5. **命名回归用例空转（子审计）。** 把 `_CITATION_KEYS_BLACKLIST` 清空后，39 条红队用例没有一条失败，所以该黑名单实际上没有被测试保护。
6. **"已脱敏草稿"并未脱敏。** 被拦截的回复仍在"uncited numbers redacted"标题下原样显示行内代码中的数字。位置：`backend/app/services/claim_validator.py:5014`。

### 治理与度量仪器（实测，经 GitHub API）

7. **合并闸门从未被满足。** 仓库总共只有 10 次 Actions 运行，全部在 2026-10-07 的同一分支。[PR #3](https://github.com/MikhailXiaomaikou/Standard-Astro-2/pull/3)（80 个文件）和 [PR #5](https://github.com/MikhailXiaomaikou/Standard-Astro-2/pull/5) 在零检查的情况下合入 `main`，`main` 未受保护。`docs/V2_GITHUB_SYNC.md:29` 记录了 Actions 未启用是有意决定，所以这是流程缺口而非代码缺陷，但它与 `CLAUDE.md` 的"两套件为绿才可合并"直接冲突。
8. **Daily 可以零盲测通过。** 盲测只在仓库变量 `DAILY_BLIND_ENABLED` 为 true 时运行（`.github/workflows/daily.yml:67`），而 `ci.yml` 里没有盲测。[PR #2](https://github.com/MikhailXiaomaikou/Standard-Astro-2/pull/2) 的盲测项就是 skipped。

### 默认配置下的数据完整性

9. **删除会话会饿死任务队列（实测）。** 删除关联了研究任务的会话后，任务永远停在排队状态，任务列表返回 409。攒够 10 个这样的孤儿任务，所有用户的任务都不再被领取。位置：`backend/app/api/chat.py:2962`、`backend/app/services/research_tasks/coordinator.py:98`。
10. **切换会话会覆盖旧会话（读码）。** 在 5 秒自动保存窗口内切到另一个会话，待保存内容会写进错误的会话并整体替换其消息。位置：`frontend/src/pages/Chat/ChatPage.tsx:567`。
11. **研究矩阵静默丢弃输入（实测）。** 请求 4 个数据集加 `w0wacdm` 模型，实际只跑了 3 个 ΛCDM 单元，被丢弃的 `sdss_6df_bao`、未知数据集和模型名在结果里出现 0 次。这直接违反"不得静默丢弃所请求数据集"。位置：`backend/app/services/research_program.py:4163`。
12. **公开分享页可伪造验证徽章（读码）。** `_validation` 字段只存在于客户端，后端原样保存，分享页据此显示"Validated against tool data"。位置：`frontend/src/pages/SharedSession/SharedSessionPage.tsx:156`。
13. **被扣留的结果可从另一个接口取到（实测）。** 任务发布状态为 withheld 时，`/api/jobs/{id}/result` 仍返回 200 和完整结果。只有任务所有者本人能取到。位置：`backend/app/api/jobs.py:86`。

### 宇宙学

14. **互斥数据集声明不对称（实测）。** 7 对 `do_not_combine_with` 只在一侧声明（如 `pantheon_plus→union3`），注册表审计仍报 34/34 干净。嵌套采样和 Cobaya 两条路径完全不检查重叠。子审计在嵌套采样里合并了 SH0ES、TRGB、CCHP 三个 H0 测量并得到结果，但该结果不可声明。
15. **CMB 压缩先验的一个系数与出处不符（实测数值）。** `backend/app/services/cosmology_likelihoods/cmb.py:58` 写的是 0.0738，公式的通行值是 0.0783。
    - 按现值，Planck 最佳拟合点给出 l_A = 301.549，偏离论文表值 +0.87σ；换成 0.0783 则偏离 +3.53σ。
    - 所以现值在数值上反而更贴近论文，但没有测试钉住它。需要对照原文判断这是抄写错误恰好补偿了别处近似，还是未记录的校准。
    - 我只通过二手文献确认了 0.0783，没有打开 1996 年原文。
16. **"94% HDI" 其实是分位区间（读码）。** `backend/app/services/cosmology_likelihoods/sampling.py:1763` 取的是 3% 和 97% 分位数，对偏斜后验与最高密度区间不同。
17. **冒烟检查与手册矛盾（实测）。** `.claude/skills/cosmology-smoke/SKILL.md` 期望压缩链达到 `publication` 档，这正是 `CLAUDE.md` 明令禁止的；它还硬编码了一个旧的绝对路径。

### 安全

18. **Google 登录按邮箱合并账户（读码）。** 每个密码账户的邮箱是合成的 `用户名@users.standardastro.app`。谁能取得该域下对应地址的 Google 身份，谁就能接管该账户，包括管理员。只影响设置了 `GOOGLE_CLIENT_ID` 的托管部署。我没有查该域名的归属。位置：`backend/app/api/auth.py:239`。
19. **工具调度不校验白名单（读码，默认配置）。** 调度器会执行全部 82 个工具名中的任意一个。
    - `query_vo_service` 接受任意 URL，可用于请求内网地址。
    - `/api/user-tools` 的宏可以运行被研究焦点隐藏的 20 个工具。
    - 位置：`backend/app/services/agent_runtime/tool_execution.py:417`。
20. **请求体限制有豁免且端点无鉴权（读码）。** `/api/export/` 和 `/api/paper/` 不受大小限制，其中导出端点匿名可达，可接收 64 MiB 的 POST。反过来，数据上传宣称支持 100 MB，实际被限制在 1 MiB。位置：`backend/app/middleware/request_body_limit.py:39`。
21. **`ENV=prod` 会跳过部分生产保护（读码）。** 配置层把 `prod` 归一化为 `production`，但 5 处代码直接比较原始字符串，例如 `backend/app/main.py:351`。

### Newton–SFR

22. **成功的重放显示"未验证"（实测）。** 结果约 198 KB，推流前的裁剪丢掉了 `newton_sfr` 和报告正文，前端于是显示"未验证"。位置：`backend/app/services/agent_runtime/sse.py:55`。
23. **报告漏掉一项不利的对照（实测）。** 结果数据显示完整模型比只用目标星系自身特征的对照更差（MAE 差的置信区间不含零），但中文报告完全没有提到这个对照。
24. **主比较几乎没有统计功效（实测，方法学局限）。** 潮汐特征在测试集上可被 11 个基线特征线性预测到 R² = 0.996，所以"加入潮汐特征是否有增益"很难被检出。

## 中低优先级

| 领域 | 发现 | 证据 |
| --- | --- | --- |
| 手册 | `CLAUDE.md` 写 D1 检查 `suspicious_author_year`，实际用例是 `D1_lcdm_before_wcdm` | 实测 |
| 手册 | `./venv/bin/ruff` 不在锁文件里；hook 用相对路径，在 `backend/` 下会失败 | 实测 |
| 文档 | `ARCHITECTURE.md` 的工具数、路由数、提示词大小均已过时；运行手册称自动部署为 `checksPass`，`render.yaml` 实为 off | 实测 |
| 配置 | 10 个代码读取的开关不在 `backend/.env.example` 中 | 实测 |
| 部署 | 签名校验身份指向前身仓库 `Standard-Astro` | 读码 |
| 部署 | 管理页默认后端地址指向旧主机，管理员密钥默认发往那里 | 读码 |
| 安全 | 管理员身份按可自选的用户名判定 | 读码 |
| 安全 | 沙箱启用后（默认关闭，生产拒绝启用）：带上下文时落回进程内执行；客户端提交的历史代码在模型调用前被重放 | 读码 |
| 前端 | 502/503/504 后会重放任意请求，包括聊天回合和无幂等键的保存 | 读码 |
| 前端 | MCMC 面板从不显示发布闸门原因；其测试对压缩链断言 "publication-ready"（后端目前不会发出该值，属潜伏问题） | 读码 |
| 宇宙学 | 声速视界 r_d 在 BAO+CMB 拟合中是自由参数，输出未披露这一选择 | 子审计 |
| 宇宙学 | 外部 Cobaya 路径比进程内路径宽松；`get_cosmology("riess22")` 静默回退到 planck18 | 子审计 |
| 研究任务 | 一个任务的过期清单会让每轮扫描抛错（需 Union3 开关） | 实测 |
| 账户 | 注销账户会删除共享的只追加账本行；团队邀请无需对方同意 | 子审计 |
| CI | Foundry 的"受保护"闸门只是注释和环境名；慢速测试不在任何工作流中运行 | 子审计 |
| 合规 | `docs/DATA_LICENSES.md` 只覆盖 Union3；LICENSE 版权占位符未填 | 子审计 |
| 国际化 | 法语 399 个、西语 389 个键与英文相同；48 个组件里有 820 处硬编码字符串 | 子审计 |

## 核查后确认健全的部分

- 距离计算与 astropy 一致到 2e-15；预设值与所引用的论文列一致；`planck18` 的 `astropy_alias` 为 `None`，对应测试和基准都在。
- DESI DR1/DR2 数据向量与协方差正确；52 个 sha256 校验全部匹配。
- 没有任何生产路径会给出 `publication_ready=True`，行为是失败即关闭。
- 手册点名的防线（B1–B5、C1–C2、D1、F 组用例、黑名单、禁用字符串）全部存在。
- 仓库和 67 次提交历史中没有密钥；所有 Actions 引用都钉到完整提交哈希。
- 前端未发现可利用的 XSS；Newton–SFR 重放可复现，多次运行字节一致。

## 未覆盖或无法核实

- 真实模型的行为：所有反捏造复现都用脚本化回复。
- 托管生产环境启动、Postgres、Celery/Redis 的实际行为。
- GitHub 的 Actions 与分支保护设置：API 返回 403，结论依据仓库文档和运行历史。
- `users.standardastro.app` 的域名归属：为避免把项目信息发给外部服务，没有查询。
- 论文原文核对：arXiv 被网络策略拦截。
- 浏览器实测：前端发现均来自读码。
- 自然措辞评测矩阵：手册要求在 Claude Code 之外运行。

## 审计结束时的状态

- 分支 `claude/nice-archimedes-0ne97b` 与 `origin/main` 一致，没有提交，无需推送。
- 留下的都是被 git 忽略的产物：`backend/venv`、`frontend/node_modules`、`frontend/dist`，以及 `.local/runtime/` 下的本地数据库和事件日志。它们会随容器回收消失。
- 复现脚本在会话临时目录里，同样会被清理。

## 参考来源

核对 z* 公式系数时查阅的文献检索结果（未能打开原始论文）：

- [Influence of the correlation prior on reconstruction of the dark energy equation of state (arXiv:1907.13298)](https://arxiv.org/pdf/1907.13298)
- [The Hubble Tension, the M Crisis of Late Time H(z) Deformation Models (arXiv:2109.06256)](https://arxiv.org/pdf/2109.06256)
- [Distance Priors from Planck Final Release (arXiv:1808.05724)](https://arxiv.org/pdf/1808.05724)
