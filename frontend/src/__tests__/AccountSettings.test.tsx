import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const api = vi.hoisted(() => ({
  getApiKeys: vi.fn(), saveApiKey: vi.fn(), deleteApiKey: vi.fn(),
  getPrivacyPreferences: vi.fn(), updatePrivacyPreferences: vi.fn(), deleteAccount: vi.fn(),
  getOperationLog: vi.fn(), clearOperationLog: vi.fn(),
  getStoredAiProvider: vi.fn(), getPreferredAiModelProfile: vi.fn(),
  writeStoredAiProvider: vi.fn(), writeStoredAiModelProfile: vi.fn(),
}));
const auth = vi.hoisted(() => ({
  user: { id: "account-settings-owner", username: "settings-owner", google_linked: false },
  loading: false,
  logout: vi.fn(),
}));

vi.mock("../api/client", async (original) => ({ ...(await original<object>()), ...api }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => auth }));
// Only the default settings page is in scope; these tabs remain separate pages.
vi.mock("../pages/ResearchHistory/ResearchHistoryPage", () => ({ default: () => <div>Research tab</div> }));
vi.mock("../pages/UserTools/UserToolsPage", () => ({ default: () => <div>Tools tab</div> }));

import AccountPage from "../pages/Account/AccountPage";
import { I18nProvider, useI18n } from "../i18n";

function LanguageSwitch() {
  const { setLang } = useI18n();
  return <><button onClick={() => setLang("en")}>English test switch</button><button onClick={() => setLang("zh")}>Chinese test switch</button></>;
}

function renderAccount() {
  return render(<MemoryRouter initialEntries={["/account"]}><I18nProvider><LanguageSwitch /><AccountPage /></I18nProvider></MemoryRouter>);
}

describe("account settings language and key explanation", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    auth.loading = false;
    localStorage.clear();
    sessionStorage.clear();
    localStorage.setItem("astro_lang", "zh");
    window.history.replaceState({}, "", "/account");
    api.getApiKeys.mockResolvedValue({ keys: [] });
    api.getPrivacyPreferences.mockResolvedValue({ analytics_enabled: false, retention_days: 45 });
    api.getOperationLog.mockReturnValue([]);
    api.getStoredAiProvider.mockReturnValue("deepseek");
    api.getPreferredAiModelProfile.mockReturnValue("deepseek:v4-pro");
  });
  afterEach(cleanup);

  it("translates every default section and accurately explains backend storage and local transport", async () => {
    renderAccount();
    await waitFor(() => expect(screen.queryByText("正在读取已保存的密钥…")).not.toBeInTheDocument());
    for (const name of ["账户", "设置", "AI 服务密钥", "隐私与删除", "坐标转换", "研究操作记录"]) {
      expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    }
    for (const name of ["设置与 API 密钥", "研究档案", "自定义工具"]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    const notice = screen.getByRole("note");
    expect(notice).toHaveTextContent("加密后保存在你的账户下");
    expect(notice).toHaveTextContent("浏览器只会收到隐藏了部分字符的密钥");
    expect(notice).toHaveTextContent("在账户设置中删除");
    expect(notice).toHaveTextContent("本地 HTTP 不提供 TLS 加密");
    expect(notice).not.toHaveTextContent("默认仅保存在你的浏览器");
    expect(screen.getByRole("combobox", { name: "模型" })).toHaveTextContent("开启思考模式，推理强度设为高");
    expect(screen.getByRole("link", { name: "隐私说明" })).toHaveAttribute("href", "/privacy");
    expect(screen.getByText("尚无操作记录。")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("API 密钥"), { target: { value: "unsaved-test-value" } });
    fireEvent.click(screen.getByRole("button", { name: "English test switch" }));
    expect(screen.getByRole("heading", { name: "Privacy and deletion" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Settings & API Keys" })).toBeInTheDocument();
    expect(screen.getByLabelText("API key")).toHaveValue("unsaved-test-value");
    expect(screen.getByRole("note")).not.toHaveTextContent("sent once over HTTPS");
    expect(api.getApiKeys).toHaveBeenCalledTimes(1);
    expect(api.getPrivacyPreferences).toHaveBeenCalledTimes(1);
    expect(api.saveApiKey).not.toHaveBeenCalled();
  });

  it("keeps only the returned mask after a mocked save and translates its status without repeating the save", async () => {
    api.saveApiKey.mockResolvedValue({ saved: true, masked_key: "test...mask" });
    renderAccount();
    await waitFor(() => expect(screen.queryByText("正在读取已保存的密钥…")).not.toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("API 密钥"), { target: { value: "test-only-not-a-real-key" } });
    fireEvent.click(screen.getByRole("button", { name: "保存密钥" }));
    expect(await screen.findByText("DeepSeek 密钥已加密保存。")).toBeInTheDocument();
    expect(api.saveApiKey).toHaveBeenCalledWith("deepseek", "test-only-not-a-real-key");
    expect(screen.getByLabelText("API 密钥")).toHaveValue("");
    expect(screen.getByText("test...mask")).toBeInTheDocument();
    expect(localStorage.getItem("astro_api_keys")).toBeNull();
    expect(sessionStorage.getItem("astro_api_keys")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "English test switch" }));
    expect(screen.getByText("DeepSeek key saved securely.")).toBeInTheDocument();
    expect(api.saveApiKey).toHaveBeenCalledTimes(1);
    expect(api.deleteApiKey).not.toHaveBeenCalled();
  });

  it("translates a stored error after a language switch while retaining server diagnostic detail", async () => {
    api.getApiKeys.mockRejectedValue({ response: { data: { detail: "TEST_SERVER_UNAVAILABLE" } } });
    renderAccount();
    expect(await screen.findByText("无法读取已保存的 API 密钥。 TEST_SERVER_UNAVAILABLE")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "English test switch" }));
    expect(screen.getByText("Could not load saved API keys. TEST_SERVER_UNAVAILABLE")).toBeInTheDocument();
    expect(api.getApiKeys).toHaveBeenCalledTimes(1);
  });

  it("preserves server retention values and opt-out meaning in both languages", async () => {
    api.updatePrivacyPreferences.mockResolvedValueOnce({ analytics_enabled: true, retention_days: 7 })
      .mockResolvedValueOnce({ analytics_enabled: false, retention_days: 7 });
    renderAccount();
    await screen.findByText(/保留 45 天/);
    const consent = screen.getByRole("checkbox");
    expect(consent).not.toBeChecked();
    fireEvent.click(consent);
    expect(await screen.findByText("已开启使用统计。统计不包含研究内容，记录将在 7 天后到期。")).toBeInTheDocument();
    expect(api.updatePrivacyPreferences).toHaveBeenNthCalledWith(1, true);
    fireEvent.click(screen.getByRole("button", { name: "English test switch" }));
    expect(screen.getByText("Optional product analytics enabled. Research content is excluded and events expire after 7 days.")).toBeInTheDocument();
    fireEvent.click(consent);
    expect(await screen.findByText("Product analytics disabled. Existing analytics events were deleted.")).toBeInTheDocument();
    expect(api.updatePrivacyPreferences).toHaveBeenNthCalledWith(2, false);
    fireEvent.click(screen.getByRole("button", { name: "Chinese test switch" }));
    expect(screen.getByText("已关闭使用统计，并删除已有的统计记录。")).toBeInTheDocument();
  });

  it("keeps deletion confirmation and reauthentication requirements while translating the warning", async () => {
    renderAccount();
    await waitFor(() => expect(screen.getByRole("checkbox")).toBeEnabled());
    fireEvent.click(screen.getByText("删除我的账户和研究数据"));
    const submit = screen.getByRole("button", { name: "永久删除账户" });
    expect(submit).toBeDisabled();
    expect(screen.getByText(/立即禁止登录，并取消正在进行的研究任务/)).toHaveTextContent("数据清理将在后台继续");
    expect(screen.getByText(/其他浏览器中的数据和已下载文件需要另行清理/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("确认用户名"), { target: { value: "wrong-owner" } });
    fireEvent.change(screen.getByLabelText("当前密码"), { target: { value: "test-only-password" } });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText("确认用户名"), { target: { value: auth.user.username } });
    expect(submit).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "English test switch" }));
    expect(screen.getByRole("button", { name: "Permanently delete account" })).toBeEnabled();
    expect(screen.getByLabelText("Confirm username")).toHaveValue(auth.user.username);
    expect(api.deleteAccount).not.toHaveBeenCalled();
    expect(auth.logout).not.toHaveBeenCalled();
  });

  it("switches the coordinate result language without changing its numbers or input", async () => {
    renderAccount();
    await waitFor(() => expect(screen.getByRole("checkbox")).toBeEnabled());
    fireEvent.change(screen.getByLabelText("赤经 RA"), { target: { value: "180" } });
    fireEvent.change(screen.getByLabelText("赤纬 Dec"), { target: { value: "45" } });
    fireEvent.click(screen.getByRole("button", { name: "转换" }));
    expect(screen.getByText(/赤经：12:00:0.00/)).toHaveTextContent("赤纬：+45:00:0.0");
    fireEvent.click(screen.getByRole("button", { name: "English test switch" }));
    expect(screen.getByText(/RA: 12:00:0.00/)).toHaveTextContent("Dec: +45:00:0.0");
    expect(screen.getByLabelText("RA")).toHaveValue("180");
  });

  it("translates account loading before mounting private settings", () => {
    auth.loading = true;
    renderAccount();
    expect(screen.getByText("正在加载账户信息…")).toBeInTheDocument();
    expect(api.getApiKeys).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "English test switch" }));
    expect(screen.getByText("Loading account…")).toBeInTheDocument();
  });

  it("translates operation labels while retaining the original recorded research text", async () => {
    api.getOperationLog.mockReturnValue([{ timestamp: "2026-09-10T05:00:00Z", type: "chat", detail: "Original user research text" }]);
    renderAccount();
    await waitFor(() => expect(screen.getByRole("checkbox")).toBeEnabled());
    expect(screen.getByText("[聊天]")).toBeInTheDocument();
    expect(screen.getByText("Original user research text")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "English test switch" }));
    expect(screen.getByText("[chat]")).toBeInTheDocument();
    expect(screen.getByText("Original user research text")).toBeInTheDocument();
    expect(api.clearOperationLog).not.toHaveBeenCalled();
  });
});
