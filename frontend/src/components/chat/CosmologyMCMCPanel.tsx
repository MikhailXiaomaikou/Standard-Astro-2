import { useState } from "react";
import { fetchResearchArtifact } from "../../api/client";

type ChainArtifactFile = {
  name?: string;
  output_path?: string;
  sha256?: string;
  size_bytes?: number;
};

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function ChainDownloads({ artifacts }: {
  artifacts: { status?: string; run_id?: string; files?: ChainArtifactFile[] };
}) {
  const [error, setError] = useState<string | null>(null);
  const files = Array.isArray(artifacts.files)
    ? artifacts.files.filter((file): file is ChainArtifactFile => file !== null && typeof file === "object")
    : [];
  if (artifacts.status !== "persisted" || files.length === 0) return null;
  const download = async (file: ChainArtifactFile) => {
    if (!file.output_path || !file.name) return;
    setError(null);
    try {
      const blob = await fetchResearchArtifact(file.output_path);
      downloadBlob(blob, file.name);
    } catch {
      setError(`Download failed for ${file.name} — the file may have been cleaned up or you may need to sign in again.`);
    }
  };
  return (
    <div style={{ marginTop: 8, fontSize: "0.72rem" }}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <span style={{ color: "var(--color-text-tertiary)" }}>
          Chains (getdist) · run {String(artifacts.run_id || "").slice(0, 8)}:
        </span>
        {files.map((file) => (
          <button
            key={file.output_path}
            type="button"
            onClick={() => { void download(file); }}
            style={{
              border: "1px solid var(--color-border)",
              borderRadius: 4,
              padding: "1px 8px",
              background: "transparent",
              color: "var(--color-text-secondary)",
              cursor: "pointer",
              fontSize: "0.72rem",
            }}
            title={file.sha256 ? `sha256: ${file.sha256}` : undefined}
          >
            {file.name}
          </button>
        ))}
      </div>
      {error && (
        <div role="alert" style={{ marginTop: 4, color: "var(--color-red, #ef4444)" }}>
          {error}
        </div>
      )}
    </div>
  );
}

type ParameterSummary = {
  median?: number;
  mean?: number;
  std?: number;
  hdi_low_94?: number;
  hdi_high_94?: number;
  rhat?: number | null;
  ess_bulk?: number | null;
  status?: string;
};

type Tension = {
  parameter?: string;
  dataset_a?: string;
  dataset_b?: string;
  delta?: number;
  sigma?: number;
  value_a?: number;
  value_b?: number;
  status?: string;
  reason?: string;
  comparison?: string;
  value_a_source?: string;
  value_b_source?: string;
  note?: string;
};

function fmt(value: unknown, digits = 4): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  if (Math.abs(value) >= 1000 || (Math.abs(value) > 0 && Math.abs(value) < 0.001)) {
    return value.toExponential(3);
  }
  return value.toFixed(digits).replace(/\.?0+$/, "");
}

type ChainTier = "publication" | "exploratory" | "blocked" | "unreported";

// The tier is only ever what the tool reported. A result without a
// recognised `chain_tier` is shown as not reported and not claimable: it is
// never inferred from `publication_ready` or a status string, which once
// labelled compressed chains "publication-ready".
function deriveChainTier(result: Record<string, unknown>): ChainTier {
  const explicit = typeof result.chain_tier === "string" ? result.chain_tier : "";
  if (explicit === "publication" || explicit === "exploratory" || explicit === "blocked") {
    return explicit;
  }
  return "unreported";
}

function stringList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string" && item.trim() !== "")
    : [];
}

const TIER_STYLE: Record<ChainTier, { label: string; color: string; bg: string; border: string }> = {
  publication: {
    label: "publication-ready",
    color: "var(--color-green)",
    bg: "color-mix(in srgb, var(--ok) 8%, transparent)",
    border: "var(--color-green)",
  },
  exploratory: {
    label: "exploratory",
    color: "var(--warn)",
    bg: "color-mix(in srgb, var(--warn) 12%, transparent)",
    border: "color-mix(in srgb, var(--warn) 45%, transparent)",
  },
  blocked: {
    label: "blocked — do not cite",
    color: "var(--danger)",
    bg: "color-mix(in srgb, var(--danger) 10%, transparent)",
    border: "color-mix(in srgb, var(--danger) 45%, transparent)",
  },
  unreported: {
    label: "tier not reported — do not cite",
    color: "var(--danger)",
    bg: "color-mix(in srgb, var(--danger) 10%, transparent)",
    border: "color-mix(in srgb, var(--danger) 45%, transparent)",
  },
};

export default function CosmologyMCMCPanel({ result }: { result: Record<string, unknown> }) {
  const rawParams = result.parameters || result.posterior_summary;
  const params = (rawParams && typeof rawParams === "object" && !Array.isArray(rawParams) ? rawParams : {}) as Record<string, ParameterSummary>;
  const diagnostics = (result.chain_diagnostics || {}) as Record<string, unknown>;
  const tier = deriveChainTier(result);
  const tierStyle = TIER_STYLE[tier];
  // The nested sampler, the diagnostics tool and an unavailable external run
  // do not use chain tiers; they mark the result itself as not claimable.
  // Say that, instead of presenting the missing tier as an omission.
  const selfDeclaredNotClaimable = tier === "unreported" && result.__do_not_claim__ === true;
  const doNotClaimReasons = stringList(result.do_not_claim_reasons);
  const status = String(result.__tool_status__ || result.analysis_status || "").toUpperCase();
  const parameterNames = Object.keys(params);
  const usedCount = Array.isArray(result.datasets_used) ? result.datasets_used.length : undefined;
  const notRunCount = Array.isArray(result.datasets_not_run) ? result.datasets_not_run.length : undefined;
  const compressed = result.compressed_likelihood_preliminary === true || result.compressed_rotation_preliminary === true;
  const fullFidelity = result.claim_scope === "executable_full_fidelity_likelihoods";
  const warnings = stringList(result.warnings);
  const exploratoryWarning = typeof result.__exploratory_warning__ === "string" ? result.__exploratory_warning__ : "";
  const publicationGate = result.publication_gate && typeof result.publication_gate === "object"
    ? result.publication_gate as Record<string, unknown>
    : null;
  const gateReasons = stringList(publicationGate?.reasons);
  // The runners repeat the gate reasons here; list only what is additional.
  const preliminaryReasons = stringList(result.preliminary_reasons).filter((reason) => !gateReasons.includes(reason));
  const modelMessage = typeof result.__message_to_model__ === "string" ? result.__message_to_model__ : "";
  const hasReturnedReason = gateReasons.length > 0 || preliminaryReasons.length > 0 || warnings.length > 0 || modelMessage !== "";
  const panelTitle = result.model === "isotropic_beta" ? "CMB Rotation" : "Cosmology MCMC";
  const tensionsRaw = Array.isArray(result.pairwise_tensions)
    ? (result.pairwise_tensions as unknown[]).filter((item): item is Tension => item !== null && typeof item === "object")
    : [];
  const tensions = tensionsRaw
    .filter((t) => typeof t.sigma === "number" && Number.isFinite(t.sigma))
    .sort((a, b) => (b.sigma ?? 0) - (a.sigma ?? 0))
    .slice(0, 8);
  const notComparableTensions = tensionsRaw
    .filter((t) => t.status === "not_comparable")
    .slice(0, 4);

  return (
    <div style={{ fontSize: "0.8rem", color: "var(--color-text-secondary)", lineHeight: 1.45 }}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 8 }}>
        <strong style={{ color: "var(--color-text-primary)" }}>{panelTitle}</strong>
        <span>{String(result.model || "model?")} · {String(result.sampler || "sampler?")}</span>
        {compressed && <span style={{ fontSize: "0.72rem" }}>compressed likelihood</span>}
        {fullFidelity && <span style={{ fontSize: "0.72rem" }}>full-fidelity likelihood</span>}
        <span
          style={{
            border: `1px solid ${tierStyle.border}`,
            color: tierStyle.color,
            background: tierStyle.bg,
            borderRadius: 4,
            padding: "1px 6px",
            fontSize: "0.7rem",
            fontWeight: 600,
          }}
        >
          {selfDeclaredNotClaimable ? "not claimable — do not cite" : tierStyle.label}
        </span>
        {status && status !== "COMPLETED" && status !== "EXPLORATORY" && <span style={{ fontSize: "0.72rem" }}>{status}</span>}
      </div>

      {tier === "exploratory" && (
        <div
          style={{
            padding: "6px 8px",
            borderLeft: "3px solid var(--warn)",
            background: "color-mix(in srgb, var(--warn) 10%, transparent)",
            color: "var(--color-text-primary)",
            marginBottom: 8,
          }}
        >
          {exploratoryWarning
            || "Exploratory chain: posterior median and 1σ range may be discussed, "
              + "but MUST NOT be quoted as a published constraint or added to a bibcode pool."}
        </div>
      )}

      {tier === "blocked" && (
        <div
          style={{
            padding: "6px 8px",
            borderLeft: "3px solid var(--danger)",
            background: "color-mix(in srgb, var(--danger) 8%, transparent)",
            color: "var(--color-text-primary)",
            marginBottom: 8,
          }}
        >
          {/* Only the tier and the returned reasons are stated. The card does
              not guess why a result was blocked. */}
          {parameterNames.length > 0
            ? "Blocked: do not cite H0, Ωm, w0, wa, σ8, or HDI numbers from this result."
            : "Blocked: no posterior parameters were returned."}
          {!hasReturnedReason && " The tool returned no reason for this tier."}
          {warnings.length === 0 && modelMessage && <div style={{ marginTop: 4 }}>{modelMessage}</div>}
        </div>
      )}

      {tier === "unreported" && (
        <div
          style={{
            padding: "6px 8px",
            borderLeft: "3px solid var(--danger)",
            background: "color-mix(in srgb, var(--danger) 8%, transparent)",
            color: "var(--color-text-primary)",
            marginBottom: 8,
          }}
        >
          {selfDeclaredNotClaimable
            ? "This tool marks its own result as not claimable (it does not use chain tiers). Do not cite its numbers."
            : "The tool did not report a chain tier for this result, so it is not claimable. Do not cite its numbers."}
          {selfDeclaredNotClaimable && doNotClaimReasons.length > 0 && (
            <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
              {doNotClaimReasons.map((reason) => <li key={reason}>{reason}</li>)}
            </ul>
          )}
          {warnings.length === 0 && modelMessage && <div style={{ marginTop: 4 }}>{modelMessage}</div>}
        </div>
      )}

      {(typeof publicationGate?.eligible === "boolean" || gateReasons.length > 0 || preliminaryReasons.length > 0 || warnings.length > 0) && (
        <div
          className="mcmc-gate-reasons"
          style={{
            padding: "6px 8px",
            border: "1px solid var(--color-border)",
            borderRadius: 4,
            color: "var(--color-text-primary)",
            marginBottom: 8,
          }}
        >
          {(typeof publicationGate?.eligible === "boolean" || gateReasons.length > 0) && (
            <div>
              <strong>Publication gate:</strong>{" "}
              {typeof publicationGate?.eligible === "boolean"
                ? (publicationGate.eligible ? "eligible" : "withheld")
                : "status not reported"}
            </div>
          )}
          {gateReasons.length > 0 && (
            <ul style={{ margin: "2px 0 4px", paddingLeft: 18 }}>
              {gateReasons.map((reason) => <li key={reason}><code>{reason}</code></li>)}
            </ul>
          )}
          {preliminaryReasons.length > 0 && (
            <>
              <div><strong>Preliminary because:</strong></div>
              <ul style={{ margin: "2px 0 4px", paddingLeft: 18 }}>
                {preliminaryReasons.map((reason) => <li key={reason}><code>{reason}</code></li>)}
              </ul>
            </>
          )}
          {warnings.length > 0 && (
            <>
              <div><strong>Warnings:</strong></div>
              <ul style={{ margin: "2px 0 0", paddingLeft: 18 }}>
                {warnings.map((warning, index) => <li key={`${index}-${warning}`}>{warning}</li>)}
              </ul>
            </>
          )}
        </div>
      )}

      {compressed && (
        <div
          style={{
            padding: "6px 8px",
            borderLeft: "3px solid var(--ok)",
            background: "color-mix(in srgb, var(--ok) 8%, transparent)",
            color: "var(--color-text-primary)",
            marginBottom: 8,
          }}
        >
          Preliminary compressed-Gaussian result. Used {usedCount ?? 0} compressed dataset(s)
          {notRunCount ? `; ${notRunCount} selected dataset(s) still need external likelihood chains.` : "."}
        </div>
      )}

      {parameterNames.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem" }}>
            <thead>
              <tr style={{ color: "var(--color-text-tertiary)", textAlign: "left" }}>
                <th style={{ padding: "3px 6px" }}>Param</th>
                <th style={{ padding: "3px 6px" }}>Median</th>
                <th style={{ padding: "3px 6px" }}>94% HDI</th>
                <th style={{ padding: "3px 6px" }}>R-hat</th>
                <th style={{ padding: "3px 6px" }}>ESS</th>
                <th style={{ padding: "3px 6px" }}>Status</th>
              </tr>
            </thead>
            <tbody>
              {parameterNames.map((name) => {
                const item = params[name] || {};
                return (
                  <tr key={name} style={{ borderTop: "1px solid var(--color-border)" }}>
                    <td style={{ padding: "3px 6px", color: "var(--color-text-primary)", fontWeight: 600 }}>{name}</td>
                    <td style={{ padding: "3px 6px" }}>{fmt(item.median)}</td>
                    <td style={{ padding: "3px 6px" }}>{fmt(item.hdi_low_94)} to {fmt(item.hdi_high_94)}</td>
                    <td style={{ padding: "3px 6px" }}>{fmt(item.rhat, 3)}</td>
                    <td style={{ padding: "3px 6px" }}>{fmt(item.ess_bulk, 0)}</td>
                    <td style={{ padding: "3px 6px" }}>{item.status || "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {tensions.length > 0 && (
        <div style={{ marginTop: 10 }}>
          <div style={{ color: "var(--color-text-primary)", fontWeight: 600, marginBottom: 4, fontSize: "0.76rem" }}>
            Parameter tensions (pairwise)
          </div>
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.72rem" }}>
              <thead>
                <tr style={{ color: "var(--color-text-tertiary)", textAlign: "left" }}>
                  <th style={{ padding: "3px 6px" }}>Param</th>
                  <th style={{ padding: "3px 6px" }}>Dataset A</th>
                  <th style={{ padding: "3px 6px" }}>Dataset B</th>
                  <th style={{ padding: "3px 6px" }}>Value A</th>
                  <th style={{ padding: "3px 6px" }}>Value B</th>
                  <th style={{ padding: "3px 6px" }}>Δ</th>
                  <th style={{ padding: "3px 6px" }}>σ</th>
                </tr>
              </thead>
              <tbody>
                {tensions.map((t, i) => {
                  const sigma = typeof t.sigma === "number" ? t.sigma : 0;
                  const strong = sigma >= 3;
                  const medium = sigma >= 2 && sigma < 3;
                  const rowBg = strong
                    ? "var(--danger-soft)"
                    : medium
                      ? "var(--warn-soft)"
                      : "transparent";
                  const sigmaColor = strong ? "var(--danger)" : medium ? "var(--warn)" : "var(--color-text-secondary)";
                  return (
                    <tr key={`${t.parameter}-${t.dataset_a}-${t.dataset_b}-${i}`} style={{ borderTop: "1px solid var(--color-border)", background: rowBg }}>
                      <td style={{ padding: "3px 6px", color: "var(--color-text-primary)", fontWeight: 600 }}>
                        {String(t.parameter || "—")}
                        {t.comparison === "derived_pairwise" ? (
                          <span title={String(t.note || "Derived comparison")} style={{ marginLeft: 4, color: "var(--color-text-tertiary)", fontWeight: 500 }}>
                            derived
                          </span>
                        ) : null}
                      </td>
                      <td style={{ padding: "3px 6px" }}>{String(t.dataset_a || "—")}</td>
                      <td style={{ padding: "3px 6px" }}>{String(t.dataset_b || "—")}</td>
                      <td style={{ padding: "3px 6px" }}>{fmt(t.value_a, 3)}</td>
                      <td style={{ padding: "3px 6px" }}>{fmt(t.value_b, 3)}</td>
                      <td style={{ padding: "3px 6px" }}>{fmt(t.delta, 3)}</td>
                      <td style={{ padding: "3px 6px", color: sigmaColor, fontWeight: strong ? 700 : 500 }}>
                        {fmt(t.sigma, 2)}σ{strong ? " ⚠" : ""}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {notComparableTensions.length > 0 && (
        <div style={{ marginTop: 8, color: "var(--color-text-tertiary)", fontSize: "0.72rem" }}>
          Not comparable: {notComparableTensions.map((t) =>
            `${String(t.parameter || "parameter")} (${String(t.dataset_a || "A")} vs ${String(t.dataset_b || "B")})`
          ).join("; ")}. {String(notComparableTensions[0]?.reason || "Missing covariance information.")}
        </div>
      )}

      {result.chain_downloads && typeof result.chain_downloads === "object" ? (
        <ChainDownloads
          artifacts={result.chain_downloads as { status?: string; run_id?: string; files?: ChainArtifactFile[] }}
        />
      ) : null}

      <div style={{ marginTop: 8, display: "flex", gap: 10, flexWrap: "wrap", color: "var(--color-text-tertiary)", fontSize: "0.72rem" }}>
        <span>seed={String(result.random_seed ?? "—")}</span>
        <span>data_hash={String(result.data_hash || "—").slice(0, 12)}</span>
        <span>samples={String(result.n_samples ?? "—")}</span>
        <span>acceptance={fmt(result.acceptance_fraction, 3)}</span>
        <span>diagnostics={String(diagnostics.overall_status || "—")}</span>
      </div>
    </div>
  );
}
