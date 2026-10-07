import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { useI18n } from "../i18n";
import ErrorBoundary from "./ErrorBoundary";

function RouteCrash({ error, retry }: { error: Error; retry: () => void }) {
  const { t } = useI18n();
  return (
    <section className="route-crash" role="alert">
      <div className="route-crash-mark" aria-hidden="true" />
      <h2 className="route-crash-title">{t("crash.title")}</h2>
      <p className="route-crash-body">{t("crash.body")}</p>
      <div className="route-crash-actions">
        <button type="button" className="btn-journal-primary" onClick={retry}>{t("crash.retry")}</button>
        <Link to="/" className="btn-journal-ghost">{t("crash.home")}</Link>
      </div>
      <details className="route-crash-details">
        <summary>{t("crash.details")}</summary>
        <pre>{error.message}</pre>
      </details>
    </section>
  );
}

/**
 * Contains a render crash to the current route. The boundary resets when the
 * path changes, so the navigation keeps working after one view fails.
 */
export default function RouteErrorBoundary({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  return (
    <ErrorBoundary
      label="route"
      resetKey={pathname}
      fallback={(error, retry) => <RouteCrash error={error} retry={retry} />}
    >
      {children}
    </ErrorBoundary>
  );
}
