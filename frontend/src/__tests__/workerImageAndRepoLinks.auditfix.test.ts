/**
 * Audit regression: the worker enrollment card and the footer still named the
 * predecessor repository. The worker launcher only accepts images signed by
 * this repository's workflows, which publish
 * ghcr.io/<owner>/<repo>/science-worker, so an operator copying the displayed
 * command got an image the preflight refuses.
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Repository whose workflows the launcher trusts, read from the script itself.
function trustedRepository(): string {
  const script = readFileSync("../deploy/start-signed-worker.sh", "utf8");
  const match = /STABLE_CERTIFICATE_IDENTITY='\^https:\/\/github\.com\/([^/]+\/[^/]+)\/\.github\/workflows\/worker-image\.yml/.exec(script);
  expect(match).not.toBeNull();
  return (match as RegExpExecArray)[1];
}

describe("repository references shown to operators (audit regression)", () => {
  it("shows the worker image the signed launcher accepts", () => {
    const page = readFileSync("src/pages/Research/ResearchWorkspacePage.tsx", "utf8");
    const image = `ghcr.io/${trustedRepository().toLowerCase()}/science-worker@sha256:`;

    expect(page).toContain(image);
    expect([...page.matchAll(/ghcr\.io\/[a-z0-9._/-]+\/science-worker/g)].map((match) => match[0]))
      .toEqual([image.replace("@sha256:", "")]);
    expect(page).toContain("./deploy/start-signed-worker.sh enroll");
  });

  it("links the footer to this repository", () => {
    const shell = readFileSync("src/components/shell/AppShell.tsx", "utf8");
    const links = [...shell.matchAll(/https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+/g)].map((match) => match[0]);

    expect(links).toEqual([`https://github.com/${trustedRepository()}`]);
  });
});
