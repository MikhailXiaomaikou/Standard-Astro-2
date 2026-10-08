// Persistent session sidebar (like Claude desktop) with the user-tools
// panel. JSX moved verbatim from ChatPage.tsx; all state stays in ChatPage.
import type { MouseEvent } from "react";
import { Icon } from "../../components/shell/Icon";
import type { ChatSessionSummary, UserProfile } from "../../api/client";
import type { UserToolDefinition } from "../../api/userTools";
import { useI18n } from "../../i18n";

export function ChatSidebar({
  sidebarCollapsed,
  setSidebarCollapsed,
  sessionSearch,
  setSessionSearch,
  sessions,
  filteredSessions,
  currentSessionId,
  user,
  userTools,
  userToolsLoading,
  userToolsError,
  refreshUserTools,
  handleUseUserTool,
  handleLoadSession,
  handleDeleteSession,
  handleNewChat,
  navigate,
}: {
  sidebarCollapsed: boolean;
  setSidebarCollapsed: (collapsed: boolean) => void;
  sessionSearch: string;
  setSessionSearch: (value: string) => void;
  sessions: ChatSessionSummary[];
  filteredSessions: ChatSessionSummary[];
  currentSessionId: string | null;
  user: UserProfile | null;
  userTools: UserToolDefinition[];
  userToolsLoading: boolean;
  userToolsError: string | null;
  refreshUserTools: () => Promise<void>;
  handleUseUserTool: (tool: UserToolDefinition) => void;
  handleLoadSession: (id: string) => Promise<void>;
  handleDeleteSession: (id: string) => Promise<void>;
  handleNewChat: (event?: MouseEvent<HTMLAnchorElement | HTMLButtonElement>) => void;
  navigate: (to: string) => void;
}) {
  const { t, lang } = useI18n();
  return (
      <aside className="chat-sidebar" aria-label={t("chat.sidebar.sessions")}>
        <div className="chat-sidebar-header">
          <a
            href="/chat?fresh_chat=1"
            role="button"
            className="chat-sidebar-new"
            data-fresh-chat="true"
            title={t("chat.ui.new_chat")}
            onClick={handleNewChat}
          >
            <Icon name="plus" size={16} /> <span>{t("chat.ui.new_chat")}</span>
          </a>
          <button
            type="button"
            className="chat-sidebar-toggle"
            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
            title={t(sidebarCollapsed ? "chat.sidebar.expand" : "chat.sidebar.collapse")}
            aria-label={t(sidebarCollapsed ? "chat.sidebar.expand" : "chat.sidebar.collapse")}
          >
            <Icon name={sidebarCollapsed ? "expand" : "collapse"} size={17} />
          </button>
        </div>
        {!sidebarCollapsed && (
          <>
            <div className="chat-sidebar-search">
              <input
                type="search"
                placeholder={t("chat.sidebar.search")}
                aria-label={t("chat.sidebar.search")}
                value={sessionSearch}
                onChange={(e) => setSessionSearch(e.target.value)}
                className="chat-sidebar-search-input"
              />
            </div>
            <div className="chat-sidebar-list" role="list">
              {sessions.length === 0 && (
                <p className="chat-sidebar-empty">
                  {t(user ? "chat.sidebar.empty" : "chat.sidebar.sign_in_sync")}
                </p>
              )}
              {filteredSessions.map((s) => (
                <div
                  key={s.id}
                  className={`chat-sidebar-item${s.id === currentSessionId ? " active" : ""}`}
                  role="listitem"
                >
                  <button
                    className="chat-sidebar-item-load"
                    onClick={() => handleLoadSession(s.id)}
                    title={s.title}
                  >
                    <span className="chat-sidebar-item-title">{s.title || t("chat.ui.new_chat")}</span>
                    <span className="chat-sidebar-item-meta">
                      {t("chat.sidebar.messages").replace("{count}", String(s.message_count))} · {new Date(s.updated_at).toLocaleDateString(lang)}
                    </span>
                  </button>
                  <button
                    className="chat-sidebar-item-delete"
                    onClick={(e) => { e.stopPropagation(); handleDeleteSession(s.id); }}
                    title={t("chat.sidebar.delete")}
                    aria-label={`${t("chat.sidebar.delete")} ${s.title}`}
                  >
                    ×
                  </button>
                </div>
              ))}
              {filteredSessions.length === 0 && sessions.length > 0 && (
                <p className="chat-sidebar-empty">{t("chat.sidebar.no_matches")}</p>
              )}
            </div>
            <div className="chat-sidebar-tools" aria-label={t("chat.sidebar.tools")}>
              <div className="chat-sidebar-tools-header">
                <span>{t("chat.sidebar.tools")}</span>
                <div className="chat-sidebar-tools-actions">
                  <button
                    type="button"
                    className="chat-sidebar-tools-link"
                    onClick={() => { void refreshUserTools(); }}
                    disabled={!user || userToolsLoading}
                    title={t("chat.sidebar.refresh_tools")}
                  >
                    {t("chat.sidebar.refresh")}
                  </button>
                  <button
                    type="button"
                    className="chat-sidebar-tools-link"
                    onClick={() => navigate("/account?tab=tools")}
                  >
                    {t("chat.sidebar.manage")}
                  </button>
                </div>
              </div>
              {!user ? (
                <p className="chat-sidebar-empty">{t("chat.sidebar.sign_in_tools")}</p>
              ) : userToolsLoading ? (
                <p className="chat-sidebar-empty">{t("chat.sidebar.loading_tools")}</p>
              ) : userToolsError ? (
                <p className="chat-sidebar-empty">{userToolsError}</p>
              ) : userTools.length === 0 ? (
                <p className="chat-sidebar-empty">{t("chat.sidebar.no_tools")}</p>
              ) : (
                <div className="chat-sidebar-tools-list">
                  {userTools.map((tool) => (
                    <button
                      type="button"
                      key={tool.tool_id}
                      className="chat-sidebar-tool-item"
                      onClick={() => handleUseUserTool(tool)}
                      title={tool.description}
                    >
                      <span className="chat-sidebar-item-title">
                        {tool.display_name || tool.tool_id}
                      </span>
                      <span className="chat-sidebar-item-meta">
                        {tool.tool_id} · {t("chat.sidebar.steps").replace("{count}", String(tool.steps?.length || 0))}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </aside>
  );
}
