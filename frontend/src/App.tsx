import { lazy, Suspense, useState, useEffect } from "react";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { I18nProvider } from "./i18n";
import { useTracking } from "./hooks/useTracking";
import CommandPalette from "./components/CommandPalette";
import OnboardingOverlay from "./components/OnboardingOverlay";
import LandingPage from "./pages/Landing/LandingPage";
import RouteErrorBoundary from "./components/RouteErrorBoundary";
import AppShell, { RouteLoading } from "./components/shell/AppShell";
import "./App.css";
// Observatory design layer — MUST come after App.css so it wins the cascade.
import "./styles/primitives.css";
import "./styles/shell.css";
import "./styles/chat.css";
import "./styles/pages.css";

// M3 (2026-05-18): DataBrowser / PipelineCanvas / ADQLPage / WorkspacePage
// deleted as dead code. Their workflows are now driven through Chat + AI
// tool calls; legacy direct-UI access was hidden under cosmology focus
// since Action 6 (2026-05-08), and post-deletion deep links 404.
const AuthPage = lazy(() => import("./pages/Auth/AuthPage"));
const TeamPage = lazy(() => import("./pages/Team/TeamPage"));
const HelpPage = lazy(() => import("./pages/Help/HelpPage"));
const ChatPage = lazy(() => import("./pages/Chat/ChatPage"));
const SharedSessionPage = lazy(() => import("./pages/SharedSession/SharedSessionPage"));
const ObservationsPage = lazy(() => import("./pages/Observations/ObservationsPage"));
const AccountPage = lazy(() => import("./pages/Account/AccountPage"));
const PapersPage = lazy(() => import("./pages/Papers/PapersPage"));
const BotPage = lazy(() => import("./pages/Bot/BotPage"));
const ClaimAuditPage = lazy(() => import("./pages/ClaimAudit/ClaimAuditPage"));
const PrivacyPage = lazy(() => import("./pages/Privacy/PrivacyPage"));
const ResearchPage = lazy(() => import("./pages/Research/ResearchPage"));
const GalaxyPage = lazy(() => import("./pages/Galaxy/GalaxyPage"));
const ResearchTasksPage = lazy(() => import("./pages/ResearchTasks/ResearchTasksPage"));
const ResearchWorkspacePage = lazy(() => import("./pages/Research/ResearchWorkspacePage"));
const FoundryPage = lazy(() => import("./pages/Foundry/FoundryPage"));

function TrackingBridge() {
  const { user } = useAuth();
  return <TrackingSession key={user?.id || "anonymous"} />;
}

function TrackingSession() {
  const location = useLocation();
  const { track, setCurrentPage, getEventCount } = useTracking();
  const [startedAt] = useState(() => Date.now());
  const [pageEnteredAt, setPageEnteredAt] = useState(() => Date.now());
  const [lastPath, setLastPath] = useState(location.pathname);

  useEffect(() => {
    const pageName = location.pathname || "/";
    setCurrentPage(pageName);
    track("session.started");

    const handleUnload = () => {
      const totalDuration = Date.now() - startedAt;
      const pageDuration = Date.now() - pageEnteredAt;
      track("session.page_view", { page_name: pageName, time_on_page_ms: pageDuration });
      track("session.ended", { total_duration_ms: totalDuration, events_count: getEventCount() });
    };

    window.addEventListener("beforeunload", handleUnload);
    return () => window.removeEventListener("beforeunload", handleUnload);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const pageName = location.pathname || "/";
    setCurrentPage(pageName);
    if (lastPath !== pageName) {
      track("session.page_view", {
        page_name: lastPath,
        time_on_page_ms: Date.now() - pageEnteredAt,
      });
      setLastPath(pageName);
      setPageEnteredAt(Date.now());
    }
  }, [lastPath, location.pathname, pageEnteredAt, setCurrentPage, track]);

  return null;
}

function App() {
  return (
    <I18nProvider>
      <BrowserRouter>
      <AuthProvider>
        <TrackingBridge />
        <AppShell>
          <RouteErrorBoundary>
            <Suspense fallback={<RouteLoading />}>
              <Routes>
                <Route path="/" element={<LandingPage />} />
                {/* M3 (2026-05-18): /search /pipeline /workspace /adql
                    routes removed (page components deleted). Deep links
                    now 404 by design. */}
                <Route path="/team" element={<TeamPage />} />
                <Route path="/help" element={<HelpPage />} />
                <Route path="/chat" element={<ChatPage />} />
                <Route path="/claim-audit" element={<ClaimAuditPage />} />
                <Route path="/bot" element={<BotPage />} />
                <Route path="/account" element={<AccountPage />} />
                <Route path="/papers" element={<PapersPage />} />
                <Route path="/papers/public/:token" element={<PapersPage />} />
                <Route path="/research" element={<ResearchPage />} />
                <Route path="/galaxy" element={<GalaxyPage />} />
                <Route path="/tasks" element={<ResearchTasksPage />} />
                <Route path="/tasks/:taskId" element={<ResearchTasksPage />} />
                <Route path="/research/workspaces/:workspaceId" element={<ResearchWorkspacePage />} />
                <Route path="/foundry" element={<FoundryPage />} />
                <Route path="/settings" element={<Navigate to="/account" replace />} />
                <Route path="/shared/:token" element={<SharedSessionPage />} />
                <Route path="/observations" element={<ObservationsPage />} />
                <Route path="/alerts" element={<Navigate to="/observations" replace />} />
                <Route path="/anomalies" element={<Navigate to="/observations" replace />} />
                <Route path="/auth" element={<AuthPage />} />
                <Route path="/privacy" element={<PrivacyPage />} />
                {/* Catch-all: any unknown path (deep links to deleted M3
                    pages, typos, copy-pasted broken URLs) lands on the
                    Landing page instead of rendering a blank <Routes> with
                    no match. */}
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </RouteErrorBoundary>
        </AppShell>
        <CommandPalette />
        <OnboardingOverlay />
      </AuthProvider>
      </BrowserRouter>
    </I18nProvider>
  );
}

export default App;
