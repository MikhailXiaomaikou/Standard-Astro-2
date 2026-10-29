# 星系绝对星等与恒星形成率的关联：本科一学期项目在 Standard Astro 2.0 中的做法

适用对象：本科生、一个学期（约 14 周）、课程级研究。本文说明如何用 2.0 的"研究任务"把这个项目做成一份有记录、可复现、如实标注局限的研究，而不是把它做成博士论文。

## 1. 研究问题与边界

**问题**：在低红移星系样本中，r 波段绝对星等 M_r（越负越亮）与恒星形成率 SFR 之间有什么关系？这个关系在恒星形成星系和宁静星系中是否不同？用比恒星形成率 sSFR = SFR/M* 代替 SFR 后，关系是否改变？

**2.0 为你做的事**：保存计划和每次运行的参数、校验上传文件的哈希、推导绝对星等、计算相关系数和线性拟合、给出分箱中位数和两个子样本、生成证据图与报告、把所有局限原样写进结果。

**2.0 不会为你做的事**：不替你下载数据、不做 K 改正、不构造体积限制样本、不剔除 AGN、不声称结果可发表。结果永远标记为 `exploratory`、`publication_ready=false`，这是设计，不是故障。

## 2. 第 1 步：自己导出星表（SDSS SkyServer）

1. 打开 SDSS SkyServer 的 SQL Search（DR17 或 DR18），运行类似下面的查询。**列名以 Schema Browser 为准**；不同 DR 的表名偶有差异，查询报错时先核对列名再改。

```sql
SELECT TOP 20000
  s.specObjID, s.z,
  p.modelMag_r, p.extinction_r,
  e.sfr_tot_p50, e.sfr_tot_p16, e.sfr_tot_p84,
  e.lgm_tot_p50, e.bptclass
FROM SpecObj AS s
  JOIN PhotoObj AS p ON p.objID = s.bestObjID
  JOIN galSpecExtra AS e ON e.specObjID = s.specObjID
WHERE s.class = 'GALAXY' AND s.zWarning = 0
  AND s.z BETWEEN 0.02 AND 0.05
  AND e.sfr_tot_p50 > -90 AND e.lgm_tot_p50 > 0
  AND p.clean = 1
```

2. 以 CSV 导出。表头必须保留。工具识别的列（大小写不敏感）：

| 用途 | 可识别的列名 | 说明 |
| --- | --- | --- |
| 红移 | `z`, `redshift` | 必需（SDSS 配置） |
| 视星等 r | `modelMag_r`, `mag_r`, `cmodelMag_r`, `petroMag_r` | SDSS 配置未提供 `absmag_r` 时必需，用于推导 M_r |
| 消光 | `extinction_r`, `a_r`, `ext_r` | 从视星等推导 M_r 时必需；缺少整列则拒绝分析，缺失、非数值或哨兵值所在行会剔除并计数；明确的 0 值有效 |
| log SFR | `sfr_tot_p50`, `log_sfr` | 必需，MPA-JHU 给的是 log10(SFR/M⊙ yr⁻¹) |
| SFR 误差 | `sfr_tot_p16` + `sfr_tot_p84` 或 `log_sfr_err` | 可选 |
| log 恒星质量 | `lgm_tot_p50`, `log_mstar` | 可选，有则计算 sSFR 并分成两组 |
| 绝对星等 | `absmag_r` | "通用配置"时必需；SDSS 配置也可提供，直接使用、不再推导 |

3. MPA-JHU 用 −9999 表示缺失，工具会自动丢弃这些行并在结果里统计丢弃原因。推导绝对星等时，消光缺失的行记为 `missing_extinction`，不会按 0 处理；若星表已有 `absmag_r`，则直接使用，不额外扣除消光，也不要求消光列。

4. 把查询语句、数据发布版本和日期写进"星表来源说明"。这段文字会原样进入计划和结果，是你报告里"数据"一节的底稿。

## 3. 第 2 步：在 2.0 中建立并运行任务

1. 登录后打开"研究任务"，新建任务，流程选择"星系绝对星等–恒星形成率关系 · 上传星表"。
2. 上传 CSV（也可以粘贴一个已经通过聊天附件上传的 `uploads/…csv` 路径）。文件归属于你的账户，其他账户无法用它运行任务。
3. 设定参数：红移范围（默认 0.02–0.05）、sSFR 分界（默认 log sSFR = −11）、自举次数、随机种子、最多分析行数。所有参数都会写进计划版本。
4. 保存计划并运行。四个步骤依次执行：分析上传星表 → 整理证据 → 核验报告主张 → 生成研究报告。
5. 结果页显示样本量、Spearman/Pearson 系数、OLS 斜率及 16–84% 自举区间、分箱中位数、恒星形成/宁静两组，以及"限制、筛选条件与星表记录"。可下载 JSON 与 Markdown 报告。
6. 想换红移范围或分界值，用"修订计划"创建新版本并重新运行；旧版本的结果原样保留，便于你在报告里比较。

## 4. 第 3 步：怎么读结果

- **绝对星等的推导**：M_r = modelMag_r − extinction_r − DM(z)。距离模数用 Planck 2018 预设宇宙学（H₀ = 67.36 km s⁻¹ Mpc⁻¹，Ω_m = 0.3153）。没有 K 改正，没有演化改正。
- **斜率的意义**：拟合模型是 log SFR = a + b·(M_r + 20)。M_r 越负越亮，所以 b < 0 表示越亮的星系恒星形成率越高；b 的单位是 dex/mag。Theil–Sen 斜率是稳健对照，大样本时在 2000 个随机子样本上计算。
- **Spearman 与 Pearson**：Spearman 只看单调性，对离群点不敏感；两者差距大时说明关系非线性或有离群点。
- **分箱中位数**：每 1 mag 一箱、至少 10 个星系，画出来就是你报告里的主图。
- **为什么要看 sSFR 和两个子样本**：亮度和 SFR 都随恒星质量增长，所以 M_r–SFR 的相关很大一部分只是"质量序列"。M_r–sSFR 的关系、以及恒星形成组与宁静组各自的斜率，才是讨论物理含义的地方。
- **p 值**：几千个星系时 p 值几乎总是 0，它不说明效应大小，请以系数和斜率为主。

## 5. 必须写进报告的局限（工具也会原样列出）

1. 星表来源由你声明，平台只记录文件哈希，未独立核验。
2. 星等限制样本在较高红移处偏向亮星系（Malmquist 偏差），样本不是体积限制样本，也没有 V_max 加权。
3. 没有 K 改正：z ≤ 0.05 时 r 波段 K 改正约为零点几等，应在讨论中估计其影响。
4. 绝对星等依赖所采用的 H₀；换一个 H₀ 会整体平移 M_r。
5. 本动速度在 z ≈ 0.02 处可造成约 0.1–0.3 mag 的距离模数误差，未建模。
6. MPA-JHU 的 SFR 有自己的定标、孔径改正和 IMF 假设，这些系统误差未传播。
7. 相关系数只描述这个样本，未做选择效应改正；相关不等于因果。

## 6. 学期进度建议（14 周）

| 周 | 内容 | 2.0 中对应的记录 |
| --- | --- | --- |
| 1–2 | 读文献：SFR 指示器、主序关系、SDSS/MPA-JHU 数据说明 | 聊天页讨论问题，形成研究问题文字 |
| 3–4 | 写 SQL、导出 CSV、检查列和缺失值 | 上传星表，填写来源说明 |
| 5–6 | 第一次运行（默认参数），学会读斜率、系数、分箱 | 计划版本 1 |
| 7–8 | 改变红移范围和 sSFR 分界，观察稳健性 | 计划版本 2、3 |
| 9–10 | 自己做主图（分箱中位数 + 拟合线），比较恒星形成/宁静两组 | 下载 JSON 作图 |
| 11–12 | 讨论局限：Malmquist、K 改正、H₀、SFR 定标；可选做扩展 | 把讨论写回报告 |
| 13–14 | 写作、互评、答辩 | 用 Markdown 报告作为附录 |

## 7. 可选扩展（量力而行）

- 用 `kcorrect` 之类的工具在本地做 K 改正，再以"通用配置"（`absmag_r` 列）上传重跑。
- 构造体积限制样本：对给定 z_max 只保留 M_r 亮于极限星等对应的绝对星等的星系，比较斜率变化。
- 用 `bptclass` 剔除 AGN/复合谱，再上传重跑。
- 换 NUV 或其他波段的绝对星等做对照。

## 8. 引用提示

写报告时请在 ADS 上核对完整书目后再引用，至少包括：SDSS 相应数据发布的官方文献；MPA-JHU 恒星质量与 SFR 方法（Kauffmann et al. 2003，Brinchmann et al. 2004）；SFR 指示器综述（Kennicutt & Evans 2012）；宇宙学参数（Planck Collaboration 2020，A&A 641，A6）；若做 K 改正，引用 Blanton & Roweis 2007。平台不会替你生成这些引用。

## 9. 这个适配在代码里的位置

工具：`backend/app/services/ai_tools/galaxy_relations.py`（只由任务协调器调用，聊天模型看不到）。工作流与合同：`backend/app/services/research_tasks/workflows.py`、`contracts.py`。前端：`frontend/src/pages/ResearchTasks/GalaxyCatalogPicker.tsx` 等。测试：`backend/tests/test_galaxy_absmag_sfr_tool.py`、`backend/tests/test_research_tasks_galaxy.py`。路线图条目：`plan/galaxy-absmag-sfr-semester-adapter.md`。
