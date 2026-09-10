import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { I18nProvider } from "../i18n";
import { chatTranslations } from "../i18n/chat";
import { ApiKeyPrompt, HonestAbstentionCard } from "../pages/Chat/ChatPanels";
import { ChatSidebar } from "../pages/Chat/ChatSidebar";
import { buildToolGroundedErrorFallback } from "../pages/Chat/chatHelpers";

describe("Chinese chat UI with the real language provider", () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem("astro_lang", "zh");
  });

  it("translates API-key guidance and sidebar controls through the shared dictionary", () => {
    render(<I18nProvider>
      <ApiKeyPrompt onSaved={vi.fn()} />
      <ChatSidebar sidebarCollapsed={false} setSidebarCollapsed={vi.fn()}
        sessionSearch="" setSessionSearch={vi.fn()} sessions={[]} filteredSessions={[]}
        currentSessionId={null} user={null} userTools={[]} userToolsLoading={false}
        userToolsError={null} refreshUserTools={vi.fn()} handleUseUserTool={vi.fn()}
        handleLoadSession={vi.fn()} handleDeleteSession={vi.fn()} handleNewChat={vi.fn()} navigate={vi.fn()} />
    </I18nProvider>);
    expect(screen.getByRole("heading", { name: "配置 API 密钥" })).toBeInTheDocument();
    expect(screen.getByText("密钥在服务器加密保存，不会写入浏览器的本地存储。")).toBeInTheDocument();
    expect(screen.getByLabelText("API 密钥")).toHaveAttribute("type", "password");
    expect(screen.getByRole("button", { name: "保存并开始" })).toBeDisabled();
    expect(screen.getByRole("complementary", { name: "对话列表" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /新建对话/ })).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "搜索对话…" })).toBeInTheDocument();
    expect(screen.getByText("我的工具")).toBeInTheDocument();
    expect(screen.queryByText("Configure API Key")).not.toBeInTheDocument();
  });

  it("translates abstention controls while preserving the original model rationale and retry text", () => {
    const onRetry = vi.fn();
    const rationale = "Original model rationale: no usable data.";
    const nextStep = "Load the registered data before making numerical claims.";
    render(<I18nProvider><HonestAbstentionCard abstention={{
      reason: "failed", failed_tools: "build_cosmology_likelihood", empty_tools: "",
      rationale, suggested_next_step: nextStep,
    }} onRetry={onRetry} /></I18nProvider>);
    expect(screen.getByRole("note", { name: "证据不足说明" })).toBeInTheDocument();
    expect(screen.getByText("工具执行失败，暂不作结论")).toBeInTheDocument();
    expect(screen.getByText(rationale)).toBeInTheDocument();
    expect(screen.getByText("build_cosmology_likelihood")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "试试下一步" }));
    expect(onRetry).toHaveBeenCalledWith(nextStep);
  });

  it("preserves tool evidence and missing-evidence requirements in the translated synthesis fallback", () => {
    const actions = [{ action: "run_cosmology_likelihood_chain", params: {} }];
    const original = structuredClone(actions);
    const message = buildToolGroundedErrorFallback("All configured AI backends failed", actions,
      (key) => chatTranslations[key]?.zh ?? key);
    expect(message).toContain("run_cosmology_likelihood_chain");
    expect(message).toContain("不会添加任何新的科学结论");
    expect(message).toContain("在引用后验、拟合、张力或显著性数值前，请重新执行缺失的证据步骤");
    expect(actions).toEqual(original);
  });
});
