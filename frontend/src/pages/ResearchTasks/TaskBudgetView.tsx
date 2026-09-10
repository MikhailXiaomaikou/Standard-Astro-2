import type { ResearchTask } from "../../api/researchTasks";
import { useI18n } from "../../i18n";

export default function TaskBudgetView({ budget }: { budget: ResearchTask["budget"] }) {
  const { t } = useI18n();
  const usage = budget?.usage ?? {};
  const limits = budget?.limits ?? {};
  if (!Object.keys(usage).length) return null;
  const measures = [
    ["attempts", "max_attempts"], ["verification_attempts", "verification_max_attempts"],
    ["finalization_attempts", "finalization_max_attempts"], ["elapsed_seconds", null],
    ["primary_elapsed_seconds", null], ["control_elapsed_seconds", "control_wall_time_seconds"],
    ["model_calls", "model_calls"], ["tokens", "tokens"],
  ] as const;
  return <details className="task-section"><summary>{t("tasks.channel.budget")}</summary>
    <dl className="task-linked-inputs">{measures.filter(([key]) => typeof usage[key] === "number").map(([key, limitKey]) => {
      const limit = limitKey ? limits[limitKey] : undefined;
      return <div key={key}><dt>{t(`tasks.channel.budget.${key}`)}</dt><dd>{usage[key]}{typeof limit === "number" && ` / ${limit}`}</dd></div>;
    })}</dl>
  </details>;
}
