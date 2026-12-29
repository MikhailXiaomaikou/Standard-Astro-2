import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { getRuntimeConfig } from "../../api/client";
import {
  createGalaxyProject, deleteGalaxyProject, getGalaxyExperiment, listGalaxyExperiments,
  listGalaxyProjects, runGalaxyExperiment,
  type GalaxyExperiment, type GalaxyInput, type GalaxyProject, type GalaxySummary,
} from "../../api/galaxy";
import GalaxyIcon from "./GalaxyIcon";
import { Icon } from "../../components/shell/Icon";
import { useAuth } from "../../context/AuthContext";
import { useI18n } from "../../i18n";
import ExperimentForm from "./ExperimentForm";
import ExperimentResult from "./ExperimentResult";
import ReadingGuide from "./ReadingGuide";
import { errorMessage, redshiftRange, runLabel, sourceLabel } from "./labels";
import "./GalaxyPage.css";

export default function GalaxyPage() {
  const { user, loading } = useAuth();
  const { lang, t } = useI18n();
  const zh = lang === "zh";
  return (
    <div className="galaxy-page">
      <header className="galaxy-head">
        <div className="galaxy-eyebrow"><GalaxyIcon name="galaxies" size={20} /> Galaxy Lab</div>
        <h1>{zh ? <><span>越亮的星系，</span><span>恒星形成率越高吗？</span></> : "Do brighter galaxies form stars faster?"}</h1>
        <p>{zh ? "探索 r 波段绝对星等与恒星形成率（SFR）的关系。"
          : "Explore r-band absolute magnitude and star formation rate with SDSS data."}</p>
        <Link to="/tasks">{zh ? "研究任务" : "Research tasks"} <Icon name="arrowRight" size={14} /></Link>
      </header>
      {loading ? <p role="status">{t("shell.loading")}</p> : user ? (
        <Projects key={user.id} owner={user.id} zh={zh} />
      ) : (
        <div className="galaxy-workbench galaxy-welcome">
          <div className="galaxy-panel">
            <h2><GalaxyIcon name="folder" />{zh ? "开始第一个项目" : "Start your first project"}</h2>
            <p>{zh ? "登录后可试用内置的 1,416 个星系样本，也可以导入自己的 CSV。每次实验都会保存到你的项目中。"
              : "Sign in to try the included sample of 1,416 galaxies or import your own CSV. Each experiment is saved in your project."}</p>
            <Link className="btn-primary" to="/auth">{t("nav.sign_in")} <Icon name="arrowRight" size={16} /></Link>
          </div>
          <ReadingGuide zh={zh} />
        </div>
      )}
    </div>
  );
}

type Starter = { run?: GalaxyExperiment; error?: string };

function Projects({ owner, zh }: { owner: string; zh: boolean }) {
  const [projects, setProjects] = useState<GalaxyProject[] | null>(null);
  const location = useLocation();
  const [projectId, setProjectId] = useState<string>(location.state?.galaxyProjectId ?? "");
  const [title, setTitle] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [action, setAction] = useState<"create" | "example" | "delete" | null>(null);
  const [starter, setStarter] = useState<Starter>();
  const pending = action !== null;
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const project = projects?.find((item) => item.id === projectId);

  useEffect(() => {
    let active = true;
    async function load() {
      const config = await getRuntimeConfig();
      if (!active) return;
      if (!config.research_tasks_enabled) {
        setError("disabled");
        return;
      }
      const items = await listGalaxyProjects();
      if (!active) return;
      setProjects(items);
      setProjectId(current => items.some(item => item.id === current) ? current : items[0]?.id ?? "");
    }
    load().catch(() => {
      if (active) setError("load");
    });
    return () => { active = false; };
  }, [revision]);

  function select(id: string, initial?: Starter) {
    setStarter(initial);
    setProjectId(id);
    setConfirming(false);
    setTitle("");
    setError("");
  }

  if (error === "disabled" && !projects) {
    return <p role="status">{zh ? "当前实例未启用研究任务，暂时无法开展星系研究。" : "Enable research tasks on this installation to use galaxy research."}</p>;
  }
  if (!projects) return error
    ? <div className="galaxy-alert" role="alert">
        {zh ? "未能读取项目。" : "Unable to load projects."}
        <button className="btn-secondary btn-small" onClick={() => { setError(""); setRevision(revision + 1); }}>{zh ? "重试" : "Retry"}</button>
      </div>
    : <p role="status">{zh ? "正在读取项目…" : "Loading projects…"}</p>;

  async function create(event: FormEvent, withExample = false) {
    event.preventDefault();
    if (!projects || pending || (!withExample && !title.trim())) return;
    setAction(withExample ? "example" : "create");
    setError("");
    try {
      const name = title.trim() || (zh ? "近邻星系的恒星形成率" : "Star formation in nearby galaxies");
      const item = await createGalaxyProject(name);
      const initial: Starter = {};
      if (withExample) {
        try {
          initial.run = await runGalaxyExperiment(item.id, { source: "sample", z_min: 0.02, z_max: 0.06 });
        } catch (failure) {
          initial.error = (zh ? "项目已创建。" : "Project created. ") +
            errorMessage(failure, zh ? "内置样本运行失败，请重试。" : "Sample fit failed. Try again.");
        }
      }
      setProjects([item, ...projects]);
      select(item.id, initial);
    } catch (failure) {
      setError(errorMessage(failure, zh ? "项目创建失败，请重试。" : "Project creation failed. Please try again."));
    } finally {
      setAction(null);
    }
  }

  async function remove() {
    if (!project || !projects || !confirming || pending) return;
    setAction("delete");
    setError("");
    try {
      await deleteGalaxyProject(project.id);
      const remaining = projects.filter((item) => item.id !== project.id);
      setProjects(remaining);
      select(remaining[0]?.id ?? "");
    } catch (failure) {
      setError(errorMessage(failure, zh ? "删除失败，请重试。" : "Unable to delete. Please try again."));
    } finally {
      setAction(null);
    }
  }

  return (
    <>
      {projects.length > 0 && (
        <div className="galaxy-project-bar">
          <label>
            <GalaxyIcon name="folder" size={19} />
            <select aria-label={zh ? "我的项目" : "My projects"} title={project?.title} value={projectId} disabled={pending} onChange={(e) => select(e.target.value)}>
              {!project && <option value="">{zh ? "选择已有项目" : "Select a project"}</option>}
              {projects.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
            </select>
            <GalaxyIcon name="chevron" size={16} />
          </label>
          {project && <>
            <button type="button" className="btn-secondary galaxy-new" disabled={pending}
              aria-label={zh ? "新建项目" : "New project"} title={zh ? "新建项目" : "New project"} onClick={() => select("")}>
              <Icon name="plus" size={17} /><span>{zh ? "新建项目" : "New project"}</span>
            </button>
            <button type="button" className="galaxy-delete" disabled={pending} aria-expanded={confirming}
              aria-label={zh ? "删除项目" : "Delete project"} title={zh ? "删除项目" : "Delete project"}
              onClick={() => { setConfirming(!confirming); setError(""); }}>
              <GalaxyIcon name="trash" size={16} /><span>{zh ? "删除项目" : "Delete project"}</span>
            </button>
          </>}
        </div>
      )}
      {confirming && project && (
        <div className="galaxy-alert" role="alert">
          {zh ? `将永久删除「${project.title}」及其所有实验。请先导出需要保留的数据。`
            : `This permanently deletes “${project.title}” and all its experiments. Export anything you want to keep first.`}
          <button className="btn-secondary btn-small" disabled={pending} onClick={() => { setConfirming(false); setError(""); }}>{zh ? "取消" : "Cancel"}</button>
          <button className="btn-secondary btn-small galaxy-confirm" disabled={pending} aria-busy={pending} onClick={remove}>
            {pending ? (zh ? "正在删除…" : "Deleting…") : (zh ? "确认删除" : "Confirm deletion")}
          </button>
        </div>
      )}
      {error && <div role="alert" className="galaxy-alert">{error}</div>}
      {project ? (
        <Workbench key={project.id} projectId={project.id} owner={owner} zh={zh} locked={pending || confirming} starter={starter} />
      ) : (
        <div className="galaxy-workbench galaxy-welcome">
          <form className="galaxy-panel" onSubmit={create}>
            <h2><GalaxyIcon name="folder" />{zh ? "新建项目" : "New project"}</h2>
            <p>{zh ? "用内置的 1,416 个星系直接绘图并保存，或创建空项目，选择其他数据。" : "Plot and save a fit with the 1,416 included galaxies, or create a project to choose your own data."}</p>
            <label>
              <span className="galaxy-title-label"><span>{zh ? "项目名称" : "Project name"}</span>
                <small id="sample-name-hint">{zh ? "使用内置样本时可留空" : "Optional for the sample"}</small>
              </span>
              <input aria-label={zh ? "项目名称" : "Project name"} aria-describedby="sample-name-hint"
                maxLength={120} value={title} disabled={pending} onChange={(e) => setTitle(e.target.value)}
                placeholder={zh ? "例如，近邻星系的恒星形成率" : "e.g. Star formation in nearby galaxies"} />
            </label>
            <button className="btn-primary" type="button" aria-busy={action === "example"} disabled={pending}
              onClick={event => create(event, true)}>
              <GalaxyIcon name="play" size={17} />
              {action === "example" ? (zh ? "正在绘图并保存…" : "Plotting and saving…") : (zh ? "用内置样本开始" : "Start with sample")}
            </button>
            <button className="btn-secondary galaxy-create" type="submit" aria-busy={action === "create"} disabled={pending || !title.trim()}>
              {action === "create" ? (zh ? "正在创建…" : "Creating…") : (zh ? "创建项目" : "Create project")} <Icon name="arrowRight" size={16} />
            </button>
            <p className="galaxy-footnote"><GalaxyIcon name="check" size={15} />{zh ? "内置样本无需下载，也无需 AI 密钥" : "No download or AI key needed"}</p>
          </form>
          <ReadingGuide zh={zh} />
        </div>
      )}
    </>
  );
}

function summary({ id, project_id, source, n, z_min, z_max, created_at }: GalaxyExperiment): GalaxySummary {
  return { id, project_id, source, n, z_min, z_max, created_at };
}

function Workbench({ projectId, owner, zh, locked, starter }: {
  projectId: string; owner: string; zh: boolean; locked: boolean; starter?: Starter;
}) {
  const location = useLocation();
  const navigate = useNavigate();
  const [initialRunId] = useState<string | undefined>(location.state?.galaxyRunId);
  const [history, setHistory] = useState<GalaxySummary[]>(() => starter?.run ? [summary(starter.run)] : []);
  const [selected, setSelected] = useState<GalaxyExperiment | null>(starter?.run ?? null);
  const [state, setState] = useState<"loading" | "running" | "ready" | "failed">(starter?.run ? "ready" : "loading");
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState(starter?.error ?? "");
  // Restore settings on explicit history navigation. Running again keeps the
  // current file picker mounted so a CSV can be reused for another range.
  const [form, setForm] = useState<{ key: number; initial: GalaxySummary | null }>({ key: 0, initial: history[0] ?? null });
  const [settingsOpen, setSettingsOpen] = useState(false);
  const busy = state === "loading" || state === "running";

  useEffect(() => {
    // A successful shortcut already returned the complete first experiment.
    // On a network failure, check the history before inviting a retry.
    if (starter?.run && revision === 0) return;
    let active = true;
    async function load() {
      const items = await listGalaxyExperiments(projectId);
      if (!active) return;
      setHistory(items);
      const initial = items.find(item => item.id === initialRunId) ?? items[0] ?? null;
      const saved = initial ? await getGalaxyExperiment(initial.id) : null;
      if (!active) return;
      if (saved) setError("");
      setSelected(saved);
      setForm(previous => ({ key: previous.key + 1, initial }));
      setState("ready");
    }
    load().catch(() => { if (active) setState("failed"); });
    return () => { active = false; };
  }, [projectId, revision, initialRunId, starter]);

  // Back from the AI draft should reopen this result. Keep only IDs in this
  // history entry and resolve them against the signed-in user's lists on return.
  useEffect(() => {
    if (state !== "ready" || error) return;
    if (location.state?.galaxyProjectId === projectId && location.state?.galaxyRunId === selected?.id) return;
    navigate(location, {
      replace: true,
      state: { ...location.state, galaxyProjectId: projectId, galaxyRunId: selected?.id },
    });
  }, [state, error, projectId, selected, location, navigate]);

  async function show(id: string) {
    if (!id || busy) return;
    setError("");
    setSelected(null);
    setState("loading");
    try {
      const saved = await getGalaxyExperiment(id);
      setSelected(saved);
      setForm(previous => ({ key: previous.key + 1, initial: history.find(item => item.id === id) ?? null }));
      setSettingsOpen(false);
      setState("ready");
    } catch {
      setState("failed");
    }
  }

  async function run(input: GalaxyInput) {
    if (busy || locked) return;
    setState("running");
    setError("");
    setSelected(null);
    try {
      const experiment = await runGalaxyExperiment(projectId, input);
      setHistory((items) => [summary(experiment), ...items]);
      setSelected(experiment);
      setSettingsOpen(false);
    } catch (failure) {
      setError(errorMessage(failure, zh ? "实验未完成，请检查数据或稍后重试。" : "Check the catalogue or try running the experiment again."));
    } finally {
      setState("ready");
    }
  }

  return (
    <div className="galaxy-workbench">
      {selected && <button type="button" className="galaxy-mobile-settings" aria-expanded={settingsOpen}
        aria-controls="galaxy-controls" onClick={() => setSettingsOpen(!settingsOpen)}>
        <GalaxyIcon name="sliders" size={17} />
        {zh ? "实验设置与记录" : "Settings and saved runs"}
        <small>{zh ? "未运行" : "Edited"}</small>
        <GalaxyIcon name="chevron" size={16} />
      </button>}
      <div className="galaxy-controls" id="galaxy-controls">
        <div className="galaxy-panel">
          <ExperimentForm key={form.key} initial={form.initial} current={selected} zh={zh} disabled={busy || locked || state === "failed"}
            running={state === "running"} onRun={run} />
          {error && <div role="alert" className="galaxy-alert">{error}</div>}
        </div>
        {history.length > 0 && (
          <section className="galaxy-panel galaxy-history">
            <h2><GalaxyIcon name="history" />{zh ? "实验记录" : "Saved experiments"}<span>{history.length}</span></h2>
            <div className="galaxy-history-picker">
              <select aria-label={zh ? "实验记录" : "Saved experiments"} value={selected?.id ?? ""}
                disabled={busy || locked} onChange={(e) => show(e.target.value)}>
                {!selected && <option value="">{zh ? "查看之前的结果" : "Open a saved result"}</option>}
                {history.map((item) => (
                  <option key={item.id} value={item.id}>
                    {runLabel(item, zh)}
                  </option>
                ))}
              </select>
              <div aria-hidden="true">
                {selected ? <>
                  <strong>{sourceLabel(selected.source, zh)} · {selected.n.toLocaleString(zh ? "zh-CN" : "en-GB")}</strong>
                  <span>{redshiftRange(selected)}</span>
                  <time dateTime={selected.created_at}>{new Date(selected.created_at).toLocaleString(zh ? "zh-CN" : "en-GB")}</time>
                </> : (zh ? "查看之前的结果" : "Open a saved result")}
              </div>
              <GalaxyIcon name="chevron" size={16} />
            </div>
          </section>
        )}
      </div>
      <div className="galaxy-output" aria-busy={busy}>
        {state === "failed" ? (
          <div className="galaxy-alert" role="alert">
            {zh ? "无法读取实验记录。" : "Unable to load saved experiments."}
            <button className="btn-secondary btn-small" onClick={() => { setState("loading"); setRevision(revision + 1); }}>{zh ? "重新加载" : "Reload"}</button>
          </div>
        ) : busy ? (
          <p className="galaxy-progress" role="status">{state === "running" ? (zh ? "正在筛选星系并拟合…" : "Selecting galaxies and fitting the data…")
            : (zh ? "正在读取实验记录…" : "Loading saved experiments…")}</p>
        ) : selected ? (
          <ExperimentResult key={selected.id} experiment={selected} history={history} zh={zh} owner={owner} />
        ) : <ReadingGuide zh={zh} />}
      </div>
    </div>
  );
}
