/**
 * Audit regression: the static frontend was served without any security
 * headers. Both shipped static-host configurations (vercel.json and the
 * nginx image) must send the same conservative set, and the
 * Content-Security-Policy must keep admitting what index.html really loads:
 * the inline theme bootstrap is allowed by hash, so editing that script
 * without updating the policy would break the page.
 */
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

function read(name: string): string {
  return readFileSync(name, "utf8");
}

function parseCsp(value: string): Map<string, string[]> {
  const directives = new Map<string, string[]>();
  for (const part of value.split(";")) {
    const [name, ...sources] = part.trim().split(/\s+/);
    if (name) directives.set(name, sources);
  }
  return directives;
}

function vercelHeaders(): Map<string, string> {
  const config = JSON.parse(read("vercel.json")) as {
    headers?: Array<{ source: string; headers: Array<{ key: string; value: string }> }>;
  };
  const rule = (config.headers ?? []).find((item) => item.source === "/(.*)");
  return new Map((rule?.headers ?? []).map((item) => [item.key.toLowerCase(), item.value]));
}

function nginxHeaders(): Map<string, string> {
  const config = read("nginx.conf");
  // Headers must be declared where the SPA documents are served: nginx does
  // not inherit add_header into a location that declares its own.
  const spa = /location \/ \{([\s\S]*?)\n {4}\}/.exec(config)?.[1] ?? "";
  const headers = new Map<string, string>();
  for (const match of spa.matchAll(/^\s*add_header\s+(\S+)\s+"([^"]*)"\s+always;/gm)) {
    headers.set(match[1].toLowerCase(), match[2]);
  }
  return headers;
}

function inlineScriptHashes(html: string): string[] {
  return [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/g)].map(
    (match) => `'sha256-${createHash("sha256").update(match[1], "utf8").digest("base64")}'`,
  );
}

const HOSTS: Array<[string, () => Map<string, string>]> = [
  ["vercel.json", vercelHeaders],
  ["nginx.conf", nginxHeaders],
];

describe.each(HOSTS)("frontend security headers in %s (audit regression)", (_name, load) => {
  it("sends the baseline hardening headers", () => {
    const headers = load();

    expect(headers.get("x-content-type-options")).toBe("nosniff");
    expect(headers.get("referrer-policy")).toBe("strict-origin-when-cross-origin");
    expect(headers.get("x-frame-options")).toBe("DENY");
    expect(headers.get("permissions-policy")).toMatch(/camera=\(\)/);
    expect(headers.get("permissions-policy")).toMatch(/microphone=\(\)/);
    expect(headers.get("permissions-policy")).toMatch(/geolocation=\(\)/);
    expect(headers.has("content-security-policy")).toBe(true);
  });

  it("locks down script execution, plugins, framing and base URLs", () => {
    const csp = parseCsp(load().get("content-security-policy") ?? "");

    expect(csp.get("default-src")).toEqual(["'self'"]);
    expect(csp.get("object-src")).toEqual(["'none'"]);
    expect(csp.get("frame-ancestors")).toEqual(["'none'"]);
    expect(csp.get("base-uri")).toEqual(["'self'"]);
    expect(csp.get("form-action")).toEqual(["'self'"]);
    const scripts = csp.get("script-src") ?? [];
    expect(scripts).toContain("'self'");
    for (const broad of ["'unsafe-inline'", "*", "https:", "http:", "data:", "blob:"]) {
      expect(scripts).not.toContain(broad);
    }
  });

  it("allows eval only while the bundled Plotly build needs it", () => {
    const scripts = parseCsp(load().get("content-security-policy") ?? "").get("script-src") ?? [];
    const dependencies = (JSON.parse(read("package.json")) as { dependencies: Record<string, string> }).dependencies;

    // plotly.js-dist-min generates its WebGL draw code with the Function
    // constructor (scattergl traces in PlotBuilder), so charts stay blank
    // without 'unsafe-eval'. Drop the source when that bundle is replaced.
    expect(scripts.includes("'unsafe-eval'")).toBe("plotly.js-dist-min" in dependencies);
  });

  it("allows the inline theme bootstrap of index.html by its current hash", () => {
    const hashes = inlineScriptHashes(read("index.html"));
    const scripts = parseCsp(load().get("content-security-policy") ?? "").get("script-src") ?? [];

    expect(hashes).toHaveLength(1);
    for (const hash of hashes) expect(scripts).toContain(hash);
    // No stale hash of an earlier inline script is left behind.
    expect(scripts.filter((source) => source.startsWith("'sha256-"))).toEqual(hashes);
  });

  it("admits the external resources the app loads", () => {
    const csp = parseCsp(load().get("content-security-policy") ?? "");
    const html = read("index.html");

    // Web fonts linked from index.html.
    expect(html).toContain("https://fonts.googleapis.com/");
    expect(csp.get("style-src")).toContain("https://fonts.googleapis.com");
    expect(csp.get("font-src")).toContain("https://fonts.gstatic.com");
    // Google sign-in (AuthPage, SettingsPage) and the Aladin Lite sky viewer.
    expect(read("src/pages/Auth/AuthPage.tsx")).toContain("https://accounts.google.com/gsi/client");
    expect(csp.get("script-src")).toContain("https://accounts.google.com/gsi/client");
    expect(csp.get("frame-src")).toContain("https://accounts.google.com/gsi/");
    expect(read("src/components/viz/AladinViewer.tsx")).toContain("https://aladin.cds.unistra.fr/");
    expect(csp.get("script-src")).toContain("https://aladin.cds.unistra.fr");
    expect(csp.get("style-src")).toContain("https://aladin.cds.unistra.fr");
    // The API origin is a build-time setting, so any HTTPS origin may be called.
    expect(csp.get("connect-src")).toEqual(expect.arrayContaining(["'self'", "https:"]));
    // Plotly's map layer starts its workers from blob: URLs.
    expect(csp.get("worker-src")).toEqual(expect.arrayContaining(["'self'", "blob:"]));
    expect(csp.get("img-src")).toEqual(expect.arrayContaining(["'self'", "data:", "blob:", "https:"]));
  });
});

describe("frontend security headers across hosts (audit regression)", () => {
  it("keeps the nginx policy identical to the Vercel one apart from the local HTTP API origin", () => {
    const vercel = parseCsp(vercelHeaders().get("content-security-policy") ?? "");
    const nginx = parseCsp(nginxHeaders().get("content-security-policy") ?? "");

    expect(vercel.size).toBeGreaterThan(0);
    expect([...nginx.keys()]).toEqual([...vercel.keys()]);
    for (const [name, sources] of vercel) {
      if (name === "connect-src") {
        // The Compose image is built against http://localhost:8000.
        expect(nginx.get(name)).toEqual([...sources, "http:"]);
      } else {
        expect(nginx.get(name)).toEqual(sources);
      }
    }
  });
});
