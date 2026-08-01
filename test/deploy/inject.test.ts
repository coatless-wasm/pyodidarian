// test/deploy/inject.test.ts
import { describe, it, expect } from "vitest";
import { injectViewerConfig } from "../../src/offline/deploy/inject";
import { mkdtempSync, writeFileSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import type { ViewerConfig } from "@coatless-wasm/exlibris";

function baseConfig(overrides: Partial<ViewerConfig> = {}): ViewerConfig {
  return {
    "schema-version": 1,
    engine: "pyodide",
    "engine-version": "314.0.2",
    "project-name": "pyodidarian",
    "mount-point": "/home/pyodide",
    panels: { editor: true, terminal: true, files: true, plot: true, environment: true },
    packages: { install: [] },
    files: [{ name: "a.py", "vfs-path": "/home/pyodide/a.py", "fetch-path": "files/a.py", "is-entry": true }],
    "auto-open": ["/home/pyodide/a.py"],
    "auto-run": ["/home/pyodide/a.py"],
    ...overrides,
  };
}

describe("injectViewerConfig", () => {
  it("writes window.__VIEWER_CONFIG__ and window.__VIEWER_ALLOW_URL_OVERRIDE__ into index.html head", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    writeFileSync(path.join(dist, "index.html"), "<head><title>x</title></head><body></body>");
    injectViewerConfig(dist, baseConfig(), false);
    const html = readFileSync(path.join(dist, "index.html"), "utf8");
    expect(html).toContain("window.__VIEWER_CONFIG__");
    expect(html).toContain("window.__VIEWER_ALLOW_URL_OVERRIDE__=false");
    expect(html).toContain("files/a.py");
    expect(html.indexOf("__VIEWER_CONFIG__")).toBeLessThan(html.indexOf("</head>"));
  });

  it("writes the allowUrlOverride flag verbatim (true)", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    writeFileSync(path.join(dist, "index.html"), "<head><title>x</title></head><body></body>");
    injectViewerConfig(dist, baseConfig(), true);
    const html = readFileSync(path.join(dist, "index.html"), "utf8");
    expect(html).toContain("window.__VIEWER_ALLOW_URL_OVERRIDE__=true");
  });

  it("serializes an empty files list as a real JSON array, not dropped or null (bare REPL)", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    writeFileSync(path.join(dist, "index.html"), "<head><title>x</title></head><body></body>");
    const config = baseConfig({ files: [], "auto-open": [], "auto-run": [] });
    injectViewerConfig(dist, config, false);
    const html = readFileSync(path.join(dist, "index.html"), "utf8");
    expect(html).toContain(`"files":[]`);
  });

  // exlibris reads config.packages.install to decide what to preload, so the install list has
  // to survive injection intact — a dropped or mangled entry means the package silently never
  // makes it into the booted session.
  it("round-trips the packages.install preload list into the injected config", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    writeFileSync(path.join(dist, "index.html"), "<head><title>x</title></head><body></body>");
    injectViewerConfig(dist, baseConfig({ packages: { install: ["pandas", "plotly"] } }), false);
    const html = readFileSync(path.join(dist, "index.html"), "utf8");
    expect(html).toContain(`"packages":{"install":["pandas","plotly"]}`);
  });

  it("escapes a malicious file name so it cannot break out of the script tag", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    writeFileSync(path.join(dist, "index.html"), "<head><title>x</title></head><body></body>");
    const maliciousName = "</script><script>alert(1)</script>.py";
    const config = baseConfig({
      files: [{ name: maliciousName, "vfs-path": "/home/pyodide/a.py", "fetch-path": "files/a.py", "is-entry": true }],
    });
    injectViewerConfig(dist, config, false);
    const html = readFileSync(path.join(dist, "index.html"), "utf8");
    const start = html.indexOf("window.__VIEWER_CONFIG__=") + "window.__VIEWER_CONFIG__=".length;
    const end = html.indexOf(";window.__VIEWER_ALLOW_URL_OVERRIDE__", start);
    const payload = html.slice(start, end);
    // (a) no literal `<` reaches the HTML tokenizer between the assignment and the closing tag.
    expect(payload).not.toContain("<");
    // (b) reversing the escapes and JSON.parse-ing recovers the original malicious name losslessly.
    const unescaped = payload
      .replace(/\\u003c/g, "<")
      .replace(/\\u003e/g, ">")
      .replace(/\\u0026/g, "&");
    const parsed = JSON.parse(unescaped);
    expect(parsed.files[0].name).toBe(maliciousName);
  });
});
