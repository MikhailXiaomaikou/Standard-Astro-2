import { useState } from "react";
import { Navigate } from "react-router-dom";
import SettingsPage from "../Settings/SettingsPage";
import ResearchHistoryPage from "../ResearchHistory/ResearchHistoryPage";
import UserToolsPage from "../UserTools/UserToolsPage";
import { useAuth } from "../../context/AuthContext";
import { useI18n } from "../../i18n";

export default function AccountPage() {
  const { user, loading } = useAuth();
  const { t } = useI18n();
  const [tab, setTab] = useState<"settings" | "research" | "tools">(() => {
    const requested = new URLSearchParams(window.location.search).get("tab");
    return requested === "tools" || requested === "research" ? requested : "settings";
  });

  if (loading) return <div className="fits-loading">{t("account.loading")}</div>;
  if (!user) return <Navigate to="/auth" replace />;

  return (
    <div className="account-page">
      <h1>{t("account.title")}</h1>
      <div className="page-tabs">
        <button
          className={`page-tab${tab === "settings" ? " active" : ""}`}
          onClick={() => setTab("settings")}
        >
          {t("account.tab.settings")}
        </button>
        <button
          className={`page-tab${tab === "research" ? " active" : ""}`}
          onClick={() => setTab("research")}
        >
          {t("account.tab.research")}
        </button>
        <button
          className={`page-tab${tab === "tools" ? " active" : ""}`}
          onClick={() => setTab("tools")}
        >
          {t("account.tab.tools")}
        </button>
      </div>
      {tab === "settings"
        ? <SettingsPage />
        : tab === "tools"
          ? <UserToolsPage />
          : <ResearchHistoryPage />}
    </div>
  );
}
