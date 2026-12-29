import { useState, useMemo } from "react";
import { GLOSSARY } from "../../data/glossary";
import { useI18n } from "../../i18n";
import type { Lang } from "../../i18n";

/* ── tiny helpers ── */

function tx(en: string, zh: string, lang: Lang): string {
  return lang === "zh" ? zh : en;
}

/* ── Tab keys ── */

type Tab = "quickstart" | "tutorials" | "glossary" | "faq" | "shortcuts";

const TABS: { key: Tab; en: string; zh: string }[] = [
  { key: "quickstart", en: "Quick Start", zh: "快速入门" },
  { key: "tutorials", en: "Research Tutorials", zh: "研究案例" },
  { key: "glossary", en: "Glossary", zh: "术语表" },
  { key: "faq", en: "FAQ", zh: "常见问题" },
  { key: "shortcuts", en: "Keyboard Shortcuts", zh: "快捷键" },
];

/* ── FAQ data ── */

interface FaqItem {
  q: { en: string; zh: string };
  a: { en: string; zh: string };
}

const FAQ_DATA: FaqItem[] = [
  {
    q: {
      en: "What databases does Standard Astro search?",
      zh: "Standard Astro 能搜索哪些数据库？",
    },
    a: {
      en: "During the provenance-v2 rollout, the active searchable sources are SIMBAD, Gaia, VizieR, NED, 2MASS, and ALMA Science Archive observation metadata. Other connectors remain visible but are marked under maintenance until their archive-version provenance is upgraded. ALMA currently provides observation metadata; derived line luminosities and FWHM values need a cited line-measurement table or literature search.",
      zh: "在 provenance-v2 溯源规范升级期间，可搜索的数据源包括 SIMBAD、Gaia、VizieR、NED、2MASS，以及 ALMA Science Archive 的观测元数据。其他数据连接仍会显示，但会标为“维护中”，直到补齐数据档案版本的溯源记录。ALMA 目前提供观测元数据；要获得派生的谱线光度和 FWHM，需使用注明引用来源的谱线测量表，或检索相关文献。",
    },
  },
  {
    q: {
      en: "Do I need to know Python to use the platform?",
      zh: "使用平台需要会 Python 吗？",
    },
    a: {
      en: "No. Describe what you want in plain language and the AI Assistant runs registered tools such as archive search, ADQL queries, spectrum analysis and cosmology fits. Python execution is off by default and cannot be enabled on production deployments.",
      zh: "不需要。用自然语言描述需求，AI 助手会调用已登记的工具，例如档案检索、ADQL 查询、光谱分析和宇宙学拟合。Python 执行默认关闭，且在生产部署中无法启用。",
    },
  },
  {
    q: {
      en: "How do I export my results for a paper?",
      zh: "如何将结果导出用于论文？",
    },
    a: {
      en: "Export a chat session from the chat header as Markdown, HTML, Jupyter Notebook, LaTeX or BibTeX. Some result cards add their own downloads, such as selected search-table rows as CSV or VOTable, or MCMC chain files. Exportability does not imply scientific publication readiness; validation status is preserved separately.",
      zh: "在聊天页顶部，可将对话导出为 Markdown、HTML、Jupyter Notebook、LaTeX 或 BibTeX。部分结果卡片也提供下载，例如将搜索表格中勾选的行下载为 CSV 或 VOTable，或下载 MCMC 链文件。能导出不代表结果已达到论文发表要求，验证状态会单独保留。",
    },
  },
  {
    q: {
      en: "How do I search for objects?",
      zh: "如何搜索天体？",
    },
    a: {
      en: "Ask the AI Assistant in plain language. It resolves object names (e.g. \"M31\") or coordinates across the connected databases and returns provenance-tagged result cards; select table rows to download them as CSV or VOTable.",
      zh: "用自然语言问 AI 助手即可。它可以按天体名称（如 \"M31\"）或坐标在已接入的数据库中检索，返回带溯源标记的结果卡片；勾选表格中的行即可下载为 CSV 或 VOTable。",
    },
  },
  {
    q: {
      en: "Can the AI write code for me?",
      zh: "AI 能为我编写代码吗？",
    },
    a: {
      en: "Partly. The AI Assistant writes and runs ADQL queries against Gaia, SIMBAD, VizieR and CADC, and calls registered tools to analyze spectra, fit line relations and run cosmology likelihoods — all from a natural language request. Python execution is off by default and cannot be enabled on production deployments.",
      zh: "部分可以。用自然语言提出需求，AI 助手就能针对 Gaia、SIMBAD、VizieR 和 CADC 编写并运行 ADQL 查询，也能调用已登记的工具分析光谱、拟合谱线关系和计算宇宙学似然。Python 执行默认关闭，且在生产部署中无法启用。",
    },
  },
  {
    q: {
      en: "How do I upload my own FITS files?",
      zh: "如何上传自己的 FITS 文件？",
    },
    a: {
      en: "Sign in, then drag and drop a FITS or CSV file into the AI chat. FITS spectra are analyzed with the spectrum-analysis tool; a CSV of your own measurements is fitted with the line luminosity–FWHM tool.",
      zh: "登录后，将 FITS 或 CSV 文件拖入 AI 聊天窗口。FITS 光谱由光谱分析工具处理；包含您自己测量数据的 CSV 表，可用谱线光度–FWHM 关系工具拟合。",
    },
  },
  {
    q: {
      en: "What is ADQL and when should I use it?",
      zh: "什么是 ADQL，什么时候应该使用它？",
    },
    a: {
      en: "ADQL (Astronomical Data Query Language) is an SQL-like language for querying astronomical databases via TAP services. Use it when you need complex queries with joins, filters, or aggregations that go beyond simple name/coordinate searches — just ask the AI Assistant to write and run the query for you.",
      zh: "ADQL（天文数据查询语言）是一种类似 SQL 的语言，用于通过 TAP 服务查询天文数据库。如果按名称或坐标搜索还不够，需要关联多个表、筛选数据或汇总统计，就可以使用 ADQL。直接让 AI 助手为您编写并运行查询即可。",
    },
  },
  {
    q: {
      en: "Can I collaborate with my team?",
      zh: "可以与团队协作吗？",
    },
    a: {
      en: "Yes. You can share a read-only or forkable research session, comment on it, and preserve its validation evidence. Long jobs and artifacts remain owner-scoped until access is explicitly granted.",
      zh: "可以。您可以将研究对话分享为只读，或允许他人复制后继续研究，也可以添加评论并保留验证证据。耗时任务和研究成果在您明确授权前，仍仅限所属账号访问。",
    },
  },
];

/* ── Tutorial data ── */

interface Tutorial {
  title: { en: string; zh: string };
  desc: { en: string; zh: string };
  outcome: { en: string; zh: string };
}

const TUTORIALS: Tutorial[] = [
  {
    title: { en: "DESI DR1 BAO Numerical Baseline", zh: "DESI DR1 BAO 数值基线" },
    desc: {
      en: "Load the registered DESI measurement vector and covariance, inspect their hashes, and run the flat-ΛCDM regression path.",
      zh: "加载已注册的 DESI 测量向量与协方差，核对数据哈希，然后运行平直 ΛCDM 回归流程。",
    },
    outcome: {
      en: "You'll get a reproducible numerical check plus an explicit preliminary—not publication-ready—gate decision.",
      zh: "您将得到可复现的数值检查结果，并明确看到状态为“初步结果，未达到论文发表要求”。",
    },
  },
  {
    title: { en: "Pantheon+SH0ES Identifiability Audit", zh: "Pantheon+SH0ES 可识别性审计" },
    desc: {
      en: "Verify the official selection, calibrator fields, fitted absolute-magnitude nuisance, covariance shape and vendored artifact hash.",
      zh: "核验官方样本筛选、标定对象字段、作为干扰参数拟合的绝对星等、协方差矩阵的形状，以及随程序提供的数据文件哈希。",
    },
    outcome: {
      en: "You'll learn why generic (z, μ, σ) rows cannot identify H0 and what the calibrated path adds.",
      zh: "您将理解为何仅凭普通的 (z, μ, σ) 数据无法确定 H0，以及加入标定后能补充哪些信息。",
    },
  },
  {
    title: { en: "Planck Likelihood Fidelity Review", zh: "Planck 似然保真度审查" },
    desc: {
      en: "Compare compressed CMB summaries with the staged full TT/TE/EE, low-ℓ and lensing likelihood path and its nuisance parameters.",
      zh: "比较压缩后的 CMB 汇总数据与分阶段提供的完整 TT/TE/EE、低多极矩和引力透镜似然流程，并检查相关干扰参数。",
    },
    outcome: {
      en: "You'll produce a claim-scope matrix rather than treating a compressed prior as a full-likelihood reproduction.",
      zh: "您将得到一张结论适用范围对照表，区分压缩先验与完整似然复现。",
    },
  },
  {
    title: { en: "BAO Dataset Independence Matrix", zh: "BAO 数据独立性矩阵" },
    desc: {
      en: "Compare DESI, SDSS and eBOSS products by redshift coverage, source identity, known overlap and declared independence group.",
      zh: "比较 DESI、SDSS 与 eBOSS 数据的红移覆盖范围、来源、已知重叠部分，以及声明的独立性分组。",
    },
    outcome: {
      en: "Unsafe co-additions are rejected with a machine-readable explanation before sampling begins.",
      zh: "存在风险的数据合并会在采样前被拒绝，并返回可由程序读取的原因。",
    },
  },
  {
    title: { en: "Strict Four-chain Diagnostics", zh: "严格四链诊断" },
    desc: {
      en: "Inspect four independent chains with rank-normalized R-hat, bulk ESS, finite within-chain variation and retained chain identity.",
      zh: "使用秩归一化 R-hat 和 bulk ESS 检查四条独立链，同时检查各链内方差是否有限，并保留每条链的标识。",
    },
    outcome: {
      en: "Intervals remain suppressed unless every required parameter passes R-hat < 1.01 and ESS ≥ 400.",
      zh: "所有必检参数都必须满足 R-hat < 1.01 且 ESS ≥ 400。未通过这项质量检查的区间结果不会提供，也不能作为有效结果引用。",
    },
  },
  {
    title: { en: "Private-to-public Paper Gate", zh: "论文公开前的发布检查" },
    desc: {
      en: "Generate a draft from a cosmology session, inspect its content-bound validation hash, edit it, and revalidate before publishing.",
      zh: "从宇宙学研究对话生成草稿，检查与草稿内容绑定的验证哈希。编辑后须重新验证，才能尝试公开发布。",
    },
    outcome: {
      en: "A failed draft stays private and visibly watermarked; any edit revokes its previous public validation.",
      zh: "验证失败的草稿会保持私有，并带有醒目水印；任何编辑都会使此前通过的公开发布验证失效。",
    },
  },
];

/* ── Main component ── */

export default function HelpPage() {
  const { lang } = useI18n();
  const [tab, setTab] = useState<Tab>("quickstart");
  const [glossaryFilter, setGlossaryFilter] = useState("");
  const [openFaq, setOpenFaq] = useState<number | null>(null);

  const filteredGlossary = useMemo(() => {
    if (!glossaryFilter.trim()) return GLOSSARY;
    const q = glossaryFilter.toLowerCase();
    return GLOSSARY.filter(
      (g) =>
        g.term.toLowerCase().includes(q) ||
        g.en.toLowerCase().includes(q) ||
        g.zh.includes(glossaryFilter),
    );
  }, [glossaryFilter]);

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      {/* Header */}
      <div>
        <h1>{tx("Help & Learning Center", "帮助与学习中心", lang)}</h1>
        <p style={{ color: "var(--color-text-secondary)", maxWidth: 820 }}>
          {tx(
            "Everything you need to run auditable observational-cosmology workflows on Standard Astro.",
            "了解如何在 Standard Astro 上开展可审计的观测宇宙学分析。",
            lang,
          )}
        </p>
      </div>

      {/* Tabs */}
      <div className="page-tabs">
        {TABS.map((t) => (
          <button
            key={t.key}
            className={`page-tab${tab === t.key ? " active" : ""}`}
            onClick={() => setTab(t.key)}
          >
            {tx(t.en, t.zh, lang)}
          </button>
        ))}
      </div>

      {/* Tab content */}
      {tab === "quickstart" && <QuickStartTab lang={lang} />}
      {tab === "tutorials" && <TutorialsTab lang={lang} />}
      {tab === "glossary" && (
        <GlossaryTab
          lang={lang}
          filter={glossaryFilter}
          setFilter={setGlossaryFilter}
          entries={filteredGlossary}
        />
      )}
      {tab === "faq" && (
        <FaqTab lang={lang} openIdx={openFaq} setOpenIdx={setOpenFaq} />
      )}
      {tab === "shortcuts" && <KeyboardShortcutsTab lang={lang} />}
    </div>
  );
}

/* ═══════════════════════════════════════
   Quick Start Tab
   ═══════════════════════════════════════ */

function QuickStartTab({ lang }: { lang: Lang }) {
  const steps: { icon: string; en: string; zh: string }[] = [
    {
      icon: "1",
      en: "Sign in and open Galaxy research. Choose Start with sample to plot 1,416 galaxies without an AI key. Use Residuals to see how far each point lies from the fitted line.",
      zh: "登录后打开「星系研究」，选择「用内置样本开始」，无需 AI 密钥就能绘制 1,416 个星系的散点图。切换到「残差图」，查看各点偏离拟合直线的程度。",
    },
    {
      icon: "2",
      en: "In Research tasks, enter a name and question. Choose Registered H₀ anchor comparison, save the plan and run it. This compares published values. If either page is missing, check whether research tasks are enabled.",
      zh: "在「研究任务」中填写任务名称和研究问题，选择「已登记的 H₀ 参考值比较」，保存并运行计划，查看两个已发表的数值。若看不到这两个页面，请检查是否已启用研究任务。",
    },
    {
      icon: "3",
      en: "For AI chat, configure a model service in Account. Try asking about M31, then check the sources on the returned tool cards.",
      zh: "如需使用 AI 聊天，请先在「账户」中配置模型服务。可以试着查询 M31，再查看工具卡片列出的数据来源。",
    },
    {
      icon: "4",
      en: "Export a chat as Markdown, HTML, Jupyter Notebook, LaTeX or BibTeX. Exportability does not imply publication readiness; validation status is preserved separately.",
      zh: "将对话导出为 Markdown、HTML、Jupyter Notebook、LaTeX 或 BibTeX。能导出不代表结果已达到论文发表要求，验证状态会单独保留。",
    },
  ];

  return (
    <div style={{ display: "grid", gap: "0.75rem" }}>
      <h2 style={{ margin: 0 }}>
        {tx("Get started in 5 minutes", "5 分钟快速入门", lang)}
      </h2>
      {steps.map((s, i) => (
        <section
          key={i}
          style={{
            display: "flex",
            gap: "1rem",
            alignItems: "flex-start",
            background: "var(--color-surface)",
            borderRadius: "var(--radius-md)",
            padding: "1rem 1.25rem",
            border: "1px solid var(--color-border)",
          }}
        >
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: 32,
              height: 32,
              borderRadius: "50%",
              background: "var(--color-accent)",
              color: "var(--text-on-accent)",
              fontWeight: 700,
              fontSize: "0.85rem",
              flexShrink: 0,
            }}
          >
            {s.icon}
          </span>
          <p style={{ margin: 0, lineHeight: 1.6 }}>{tx(s.en, s.zh, lang)}</p>
        </section>
      ))}

      {/* Existing feature cards */}
      <h3 style={{ marginTop: "0.5rem", marginBottom: 0 }}>
        {tx("Feature Overview", "功能概览", lang)}
      </h3>
      <div
        style={{
          display: "grid",
          gap: "0.75rem",
          gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))",
        }}
      >
        {/* M3 (2026-05-18) removed the Data Browser / ADQL / Pipeline pages;
            these cards describe the chat-driven workflows that replaced them. */}
        <FeatureCard
          title={tx("Archive Search", "档案库检索", lang)}
          desc={tx(
            "Ask the AI Assistant to search the connected archives by object name or coordinates. Results return as tool cards with provenance; select table rows to download them as CSV or VOTable.",
            "让 AI 助手按天体名称或坐标检索已接入的档案库。结果以带溯源信息的工具卡片返回；勾选表格中的行即可下载为 CSV 或 VOTable。",
            lang,
          )}
        />
        <FeatureCard
          title="ADQL"
          desc={tx(
            "Ask the assistant to write and run ADQL/TAP queries against Gaia, SIMBAD, VizieR or CADC; broad queries fall back to async TAP automatically. Result cards show the query that was actually executed.",
            "让助手针对 Gaia、SIMBAD、VizieR 或 CADC 编写并运行 ADQL/TAP 查询；较大的查询会自动转入异步 TAP。结果卡片会显示实际执行的查询。",
            lang,
          )}
        />
        <FeatureCard
          title={tx("Papers", "论文草稿", lang)}
          desc={tx(
            "Turn a chat session into a paper draft: the session's analysis is validated first, then a LaTeX draft with citations is generated and managed on the Papers page.",
            "将研究对话整理成论文草稿：先验证对话中的分析，再生成带引用的 LaTeX 草稿，并在论文页面管理。",
            lang,
          )}
        />
        <FeatureCard
          title={tx("AI Assistant", "AI 助手", lang)}
          desc={tx(
            "The assistant runs registered tools — archive search, ADQL, spectrum analysis, line-relation fitting, cosmology likelihoods and literature search — and returns results as tool cards. Python execution is off by default.",
            "助手通过已登记的工具检索数据档案和文献、运行 ADQL 查询、分析光谱、拟合谱线关系或计算宇宙学似然，结果会显示在工具卡片中。Python 执行默认关闭。",
            lang,
          )}
        />
        <FeatureCard
          title={tx("Exports", "导出", lang)}
          desc={tx(
            "Chats export as Jupyter notebook, Markdown, HTML, LaTeX or BibTeX; selected rows of a search table download as CSV or VOTable. Being exportable does not make a result publication-ready.",
            "对话可导出为 Jupyter notebook、Markdown、HTML、LaTeX 或 BibTeX；搜索表格中勾选的行可下载为 CSV 或 VOTable。能导出不代表结果已达到论文发表要求。",
            lang,
          )}
        />
      </div>
    </div>
  );
}

function FeatureCard({ title, desc }: { title: string; desc: string }) {
  return (
    <div
      style={{
        background: "var(--color-surface)",
        borderRadius: "var(--radius-md)",
        padding: "1rem 1.25rem",
        border: "1px solid var(--color-border)",
      }}
    >
      <h4 style={{ margin: "0 0 0.4rem 0", color: "var(--color-accent)" }}>
        {title}
      </h4>
      <p style={{ margin: 0, color: "var(--color-text-secondary)", fontSize: "0.88rem", lineHeight: 1.55 }}>
        {desc}
      </p>
    </div>
  );
}

/* ═══════════════════════════════════════
   Research Tutorials Tab
   ═══════════════════════════════════════ */

function TutorialsTab({ lang }: { lang: Lang }) {
  return (
    <div style={{ display: "grid", gap: "0.75rem" }}>
      <h2 style={{ margin: 0 }}>
        {tx("Research Templates", "研究模板", lang)}
      </h2>
      <p style={{ color: "var(--color-text-secondary)", margin: 0, maxWidth: 720 }}>
        {tx(
          "Each template guides you through a complete analysis using real data. Click a template in the AI Assistant to begin.",
          "每个模板都会引导您使用真实数据完成分析。在 AI 助手中选择模板即可开始。",
          lang,
        )}
      </p>
      {TUTORIALS.map((t, i) => (
        <div
          key={i}
          style={{
            background: "var(--color-surface)",
            borderRadius: "var(--radius-md)",
            padding: "1.25rem",
            border: "1px solid var(--color-border)",
          }}
        >
          <h3 style={{ margin: "0 0 0.4rem 0", color: "var(--color-accent)" }}>
            {tx(t.title.en, t.title.zh, lang)}
          </h3>
          <p style={{ margin: "0 0 0.5rem 0", lineHeight: 1.55 }}>
            {tx(t.desc.en, t.desc.zh, lang)}
          </p>
          <p
            style={{
              margin: 0,
              fontSize: "0.85rem",
              color: "var(--color-text-secondary)",
              fontStyle: "italic",
            }}
          >
            {tx("Outcome: ", "预期结果：", lang)}
            {tx(t.outcome.en, t.outcome.zh, lang)}
          </p>
        </div>
      ))}
    </div>
  );
}

/* ═══════════════════════════════════════
   Glossary Tab
   ═══════════════════════════════════════ */

function GlossaryTab({
  lang,
  filter,
  setFilter,
  entries,
}: {
  lang: Lang;
  filter: string;
  setFilter: (v: string) => void;
  entries: typeof GLOSSARY;
}) {
  return (
    <div style={{ display: "grid", gap: "0.75rem" }}>
      <h2 style={{ margin: 0 }}>
        {tx("Astronomy Glossary", "天文术语表", lang)}
      </h2>

      {/* Search */}
      <input
        type="text"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        placeholder={tx(
          "Filter terms (e.g. redshift, parallax, FITS)...",
          "搜索术语（如红移、视差、FITS）…",
          lang,
        )}
        style={{
          width: "100%",
          maxWidth: 480,
          padding: "0.55rem 0.9rem",
          borderRadius: "var(--radius-sm)",
          border: "1px solid var(--color-border)",
          background: "var(--color-surface)",
          color: "var(--color-text)",
          fontSize: "0.88rem",
          outline: "none",
        }}
      />

      <p style={{ margin: 0, color: "var(--color-text-tertiary)", fontSize: "0.82rem" }}>
        {tx(
          `Showing ${entries.length} of ${GLOSSARY.length} terms`,
          `当前显示 ${entries.length} 个，共 ${GLOSSARY.length} 个术语`,
          lang,
        )}
      </p>

      {/* Term list */}
      <div
        style={{
          display: "grid",
          gap: "1px",
          background: "var(--color-border)",
          borderRadius: "var(--radius-md)",
          overflow: "hidden",
          border: "1px solid var(--color-border)",
        }}
      >
        {entries.map((g, i) => (
          <div
            key={i}
            style={{
              display: "grid",
              gridTemplateColumns: "220px 1fr",
              gap: "1rem",
              padding: "0.7rem 1rem",
              background: "var(--color-surface)",
              alignItems: "baseline",
            }}
          >
            <span
              style={{
                fontWeight: 600,
                color: "var(--color-accent)",
                fontSize: "0.88rem",
              }}
            >
              {g.term}
            </span>
            <span
              style={{
                color: "var(--color-text-secondary)",
                fontSize: "0.85rem",
                lineHeight: 1.5,
              }}
            >
              {lang === "zh" ? g.zh : g.en}
            </span>
          </div>
        ))}
        {entries.length === 0 && (
          <div
            style={{
              padding: "2rem",
              textAlign: "center",
              color: "var(--color-text-tertiary)",
              background: "var(--color-surface)",
            }}
          >
            {tx("No matching terms found.", "未找到匹配的术语。", lang)}
          </div>
        )}
      </div>
    </div>
  );
}

/* ═══════════════════════════════════════
   FAQ Tab
   ═══════════════════════════════════════ */

function FaqTab({
  lang,
  openIdx,
  setOpenIdx,
}: {
  lang: Lang;
  openIdx: number | null;
  setOpenIdx: (v: number | null) => void;
}) {
  return (
    <div style={{ display: "grid", gap: "0.75rem" }}>
      <h2 style={{ margin: 0 }}>
        {tx("Frequently Asked Questions", "常见问题", lang)}
      </h2>
      <div style={{ display: "grid", gap: "2px" }}>
        {FAQ_DATA.map((faq, i) => {
          const isOpen = openIdx === i;
          return (
            <div
              key={i}
              style={{
                background: "var(--color-surface)",
                borderRadius: "var(--radius-sm)",
                border: "1px solid var(--color-border)",
                overflow: "hidden",
              }}
            >
              <button
                onClick={() => setOpenIdx(isOpen ? null : i)}
                style={{
                  width: "100%",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "0.85rem 1rem",
                  background: "none",
                  border: "none",
                  color: "var(--color-text)",
                  fontSize: "0.9rem",
                  fontWeight: 600,
                  cursor: "pointer",
                  textAlign: "left",
                }}
              >
                <span>{tx(faq.q.en, faq.q.zh, lang)}</span>
                <span
                  style={{
                    flexShrink: 0,
                    marginLeft: "1rem",
                    transition: "transform 0.2s ease",
                    transform: isOpen ? "rotate(180deg)" : "rotate(0)",
                    color: "var(--color-text-secondary)",
                  }}
                >
                  ▾
                </span>
              </button>
              {isOpen && (
                <div
                  style={{
                    padding: "0 1rem 0.85rem 1rem",
                    color: "var(--color-text-secondary)",
                    fontSize: "0.88rem",
                    lineHeight: 1.6,
                  }}
                >
                  {tx(faq.a.en, faq.a.zh, lang)}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

/* ═══════════════════════════════════════
   Keyboard Shortcuts Tab
   ═══════════════════════════════════════ */

interface Shortcut {
  keys: string;
  desc: { en: string; zh: string };
}

// M3 (2026-05-18): the Pipeline-editor Undo/Redo rows were removed together
// with the Pipeline page — do not document shortcuts for deleted surfaces.
const SHORTCUTS: Shortcut[] = [
  { keys: "Cmd/Ctrl + K", desc: { en: "Open command palette", zh: "打开命令面板" } },
  { keys: "Escape", desc: { en: "Close dialogs, panels, and command palette", zh: "关闭对话框、面板和命令面板" } },
  {
    keys: "Enter",
    desc: { en: "Send message (Chat) / Execute command (Command palette)", zh: "发送消息（聊天）/ 执行命令（命令面板）" },
  },
  { keys: "Shift + Enter", desc: { en: "New line in chat input", zh: "在聊天输入框中换行" } },
  { keys: "Tab", desc: { en: "Navigate between interactive elements", zh: "在可操作的界面元素之间切换" } },
  { keys: "Arrow Up / Down", desc: { en: "Navigate command palette results", zh: "浏览命令面板结果" } },
];

function KeyboardShortcutsTab({ lang }: { lang: Lang }) {
  return (
    <div style={{ display: "grid", gap: "0.75rem" }}>
      <h2 style={{ margin: 0 }}>
        {tx("Keyboard Shortcuts", "快捷键", lang)}
      </h2>
      <p style={{ color: "var(--color-text-secondary)", margin: 0, maxWidth: 720 }}>
        {tx(
          "Use these shortcuts to work faster across the platform.",
          "使用这些快捷键提高平台操作效率。",
          lang,
        )}
      </p>

      <div
        style={{
          display: "grid",
          gap: "1px",
          background: "var(--color-border)",
          borderRadius: "var(--radius-md)",
          overflow: "hidden",
          border: "1px solid var(--color-border)",
        }}
      >
        {/* Header row */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "280px 1fr",
            gap: "1rem",
            padding: "0.7rem 1rem",
            background: "var(--color-surface)",
            fontWeight: 600,
            fontSize: "0.85rem",
            color: "var(--color-text-secondary)",
          }}
        >
          <span>{tx("Shortcut", "快捷键", lang)}</span>
          <span>{tx("Action", "操作", lang)}</span>
        </div>

        {/* Shortcut rows */}
        {SHORTCUTS.map((s, i) => (
          <div
            key={i}
            style={{
              display: "grid",
              gridTemplateColumns: "280px 1fr",
              gap: "1rem",
              padding: "0.7rem 1rem",
              background: "var(--color-surface)",
              alignItems: "baseline",
            }}
          >
            <span>
              {s.keys.split(" / ").map((k, j) => (
                <span key={j}>
                  {j > 0 && (
                    <span
                      style={{
                        color: "var(--color-text-tertiary)",
                        fontSize: "0.82rem",
                        margin: "0 0.35rem",
                      }}
                    >
                      or
                    </span>
                  )}
                  <kbd
                    style={{
                      display: "inline-block",
                      padding: "0.15rem 0.45rem",
                      borderRadius: "var(--radius-sm)",
                      border: "1px solid var(--color-border)",
                      background: "var(--color-bg, #f5f5f5)",
                      fontFamily: "inherit",
                      fontSize: "0.82rem",
                      fontWeight: 600,
                      color: "var(--color-accent)",
                      lineHeight: 1.6,
                    }}
                  >
                    {k.trim()}
                  </kbd>
                </span>
              ))}
            </span>
            <span
              style={{
                color: "var(--color-text-secondary)",
                fontSize: "0.85rem",
                lineHeight: 1.5,
              }}
            >
              {tx(s.desc.en, s.desc.zh, lang)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
