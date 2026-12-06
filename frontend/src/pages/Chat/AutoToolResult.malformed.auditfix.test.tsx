// Audit fix F10 (renderer side): stored or relayed tool results are not
// guaranteed to match their schema. A wrong-typed field must not throw away
// the rest of the card.
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { I18nProvider } from "../../i18n";
import { AutoToolResult } from "./AutoToolResult";

function renderResult(toolName: string, result: Record<string, unknown>) {
  return render(
    <I18nProvider>
      <AutoToolResult toolName={toolName} result={result} />
    </I18nProvider>,
  );
}

describe("AutoToolResult with malformed fields", () => {
  it("renders an ADQL result whose columns field is not a list", () => {
    renderResult("run_adql", { success: true, row_count: 3, columns: "ra,dec" });

    expect(screen.getByText(/Columns:/)).toBeInTheDocument();
  });

  it("renders literature results that contain null entries", () => {
    renderResult("search_literature", {
      success: true,
      results: [null, { title: "A real paper", bibcode: "2020A&A...641A...6P" }, "junk"],
    });

    expect(screen.getByText(/A real paper/)).toBeInTheDocument();
  });

  it("renders Python output when stdout is an object and figures is not a list", () => {
    renderResult("run_python", {
      success: true,
      stdout: { value: 42 },
      figures: { 0: "not-a-list" },
    });

    expect(screen.getByText(/"value":42/)).toBeInTheDocument();
    expect(screen.queryByAltText(/Figure 1/)).not.toBeInTheDocument();
  });

  it("still renders well-formed Python output unchanged", () => {
    renderResult("run_python", { success: true, stdout: "hello from the sandbox", figures: [] });

    expect(screen.getByText("hello from the sandbox")).toBeInTheDocument();
  });
});
