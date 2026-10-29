import { useEffect, useState } from "react";

import { getRuntimeConfig, type RuntimeConfig } from "../../api/client";

type Notice = NonNullable<RuntimeConfig["privacy_notice"]>;
// "incomplete": the backend answered without operator identity (allowed only
// outside production). "unavailable": the configuration could not be read,
// so nothing is known about the operator. Both fail closed.
type NoticeState =
  | { status: "loading" }
  | { status: "ready"; notice: Notice }
  | { status: "incomplete" }
  | { status: "unavailable" };

function filled(value: unknown): value is string {
  return typeof value === "string" && value.trim() !== "";
}

export default function PrivacyPage() {
  const [state, setState] = useState<NoticeState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    void getRuntimeConfig()
      .then((config) => {
        if (cancelled) return;
        const candidate = config.privacy_notice;
        const complete = Boolean(
          candidate
          && filled(candidate.operator_name)
          && filled(candidate.contact)
          && filled(candidate.jurisdiction),
        );
        setState(complete && candidate ? { status: "ready", notice: candidate } : { status: "incomplete" });
      })
      .catch(() => { if (!cancelled) setState({ status: "unavailable" }); });
    return () => { cancelled = true; };
  }, [attempt]);

  const notice = state.status === "ready" ? state.notice : null;

  return (
    <div className="settings-page" style={{ maxWidth: 900, margin: "0 auto" }}>
      <h1>Privacy Notice / 隐私说明</h1>
      {notice ? (
        <section className="settings-section" aria-labelledby="operator-heading">
          <h2 id="operator-heading">Hosted operator / 线上运营方</h2>
          <dl style={{ display: "grid", gridTemplateColumns: "minmax(140px, 220px) 1fr", gap: "8px 18px" }}>
            <dt>Operator / 运营主体</dt><dd>{notice.operator_name}</dd>
            <dt>Privacy contact / 隐私事务联系方式</dt><dd>{notice.contact}</dd>
            <dt>Jurisdiction / 适用法域</dt><dd>{notice.jurisdiction}</dd>
          </dl>
        </section>
      ) : state.status === "incomplete" ? (
        <p className="error-banner" role="alert">
          This instance did not publish its required operator details. Do not submit personal or unpublished research data.
          此服务尚未公布必需的运营方信息。请勿提交个人数据或未公开的研究资料。
        </p>
      ) : state.status === "unavailable" ? (
        <div className="error-banner" role="alert">
          <p>
            Operator details could not be loaded because the server did not respond. Until they load, do not submit
            personal or unpublished research data.
            服务器未响应，无法加载运营方信息。在成功加载这些信息前，请勿提交个人数据或未公开的研究资料。
          </p>
          <button
            type="button"
            className="btn-secondary btn-small"
            style={{ marginTop: 10 }}
            onClick={() => {
              setState({ status: "loading" });
              setAttempt((value) => value + 1);
            }}
          >
            Try again / 重试
          </button>
        </div>
      ) : <p>Loading operator details… / 正在加载运营方信息…</p>}

      <section className="settings-section">
        <h2>What is processed / 处理哪些数据</h2>
        <p>
          The service processes account details, research chats and files, tool provenance, Claim Audits,
          Evidence Packs, and encrypted user-provided model keys as needed to provide the requested features.
          为提供您请求的功能，服务会按需处理账号资料、研究对话与文件、工具溯源记录、结论核查、证据包，以及您提供、由服务加密保存的模型服务密钥。
        </p>
        <p>
          Research content may be sent to the model or archive provider selected for a task. Do not place secrets
          or unauthorized data in public comments or shared results. 研究内容可能会发送给任务所选的模型服务或数据档案服务。请勿在公开评论或共享结果中包含密钥等机密信息，或未经授权使用的数据。
        </p>
      </section>

      <section className="settings-section">
        <h2>Analytics and retention / 使用统计与数据保留</h2>
        <p>
          Optional product analytics are off by default and require explicit consent. They use a strict coarse-event
          allowlist and exclude claims, prompts, paper identifiers, tool parameters, raw errors, and scientific values.
          可选的产品使用统计默认关闭，只有在您明确同意后才会启用。它仅记录允许列表中的概略事件，不收集结论、提示词、论文标识、工具参数、错误原文或科研数值。
        </p>
        <p>
          Separate coarse inference operations metrics (provider/model class, token counts, latency, cost, success,
          and an allowlisted error class) are needed for reliability and billing and are not controlled by the optional
          analytics toggle. Both stores have a 30-day production retention target and an hourly purge with retries;
          scheduler or database outages may delay physical deletion and must be monitored by the operator.
          为保障服务可靠性并用于计费，系统还会单独记录概略的推理运行指标，包括模型服务/模型类别、token 数、耗时、成本、成功状态，以及允许列表中的错误类别。这些记录不受可选使用统计开关控制。两类记录在生产环境中的目标保留期限均为 30 天，系统每小时清理一次，失败后会重试。调度器或数据库故障可能延迟数据的实际删除，运营方必须持续监控。
        </p>
        <p>
          Research records and private Evidence Packs remain until the user deletes them or the account, unless the
          operator publishes a shorter period. 研究记录和私有证据包默认会一直保留，直到您删除相应记录或账号，除非运营方另行公布更短的保留期限。
        </p>
      </section>

      <section className="settings-section">
        <h2>Deletion and rights / 删除与用户权利</h2>
        <p>
          Account deletion immediately disables login and schedules removal of owned database records, caches, and
          all versions of owned objects. A restore-safe tombstone prevents an older backup from reviving the account;
          backup expiry is targeted at 30 days. 删除账号后，登录权限会立即停用，系统会安排清理该账号的数据库记录、缓存及存储对象的所有版本。系统会保留删除标记，防止恢复旧备份时重新启用已删除的账号；备份的目标到期期限为 30 天。
        </p>
        <p>Use the privacy contact above for access, correction, deletion, or other rights requests. 如需访问、更正或删除您的数据，或行使其他权利，请通过上方隐私事务联系方式提出请求。</p>
      </section>

      <section className="settings-section">
        <h2>Deployment-specific disclosures / 此服务须披露的信息</h2>
        <p>
          Before inviting users, the operator must publish the actually enabled model, OAuth, archive, hosting,
          object-storage and logging subprocessors; infrastructure-log/IP retention; and the tested database/object
          backup and version-expiry schedule. If this instance has not supplied that list through the operator contact,
          its privacy release gate is not complete and users should not submit personal or unpublished research data.
          邀请用户前，运营方必须公布实际启用的模型服务、OAuth、数据档案、托管、对象存储和日志服务，基础设施日志/IP 的保留期限，以及经过验证的数据库和存储对象备份计划与版本到期安排。如果此服务尚未通过运营方联系方式提供这些信息，就还未完成上线所需的隐私检查。此时请勿提交个人数据或未公开的研究资料。
        </p>
        <p>
          Ordinary sign-out removes authentication and account-scoped analytics state and unloads protected pages,
          but downloaded files, browser caches, and some non-sensitive UI preferences may remain. External providers
          apply their own retention/deletion processes. 正常退出登录会清除身份验证信息和该账号的使用统计状态，并关闭需要登录才能访问的页面。已下载的文件、浏览器缓存和部分非敏感界面偏好可能仍会保留；外部服务则按各自的流程保留和删除数据。
        </p>
      </section>
    </div>
  );
}
