// test/deploy/inject.test.ts
import { describe, it, expect } from "vitest";
import { injectDeployConfig } from "../../src/offline/deploy/inject";
import { mkdtempSync, writeFileSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

describe("injectDeployConfig", () => {
  it("writes a __VIEWER_DEPLOY__ script into index.html head", () => {
    const dist = mkdtempSync(path.join(tmpdir(), "dist-"));
    writeFileSync(path.join(dist, "index.html"), "<head><title>x</title></head><body></body>");
    injectDeployConfig(dist, {
      files: [{ name: "a.py", vfsPath: "/home/pyodide/a.py", fetchPath: "files/a.py", isEntry: true }],
      autoRun: ["/home/pyodide/a.py"], allowUrlOverride: false,
    });
    const html = readFileSync(path.join(dist, "index.html"), "utf8");
    expect(html).toContain("window.__VIEWER_DEPLOY__");
    expect(html).toContain("files/a.py");
    expect(html.indexOf("__VIEWER_DEPLOY__")).toBeLessThan(html.indexOf("</head>"));
  });
});
