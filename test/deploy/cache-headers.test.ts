// test/deploy/cache-headers.test.ts
import { describe, it, expect } from "vitest";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { headerRules, renderHeaders, writeHeaders } from "../../src/deploy/cache-headers";

/** Parse the emitted `_headers` back into path -> headers, the way a host reads it. */
function parseHeaders(text: string): Record<string, Record<string, string>> {
  const out: Record<string, Record<string, string>> = {};
  let current = "";
  for (const raw of text.split("\n")) {
    if (!raw.trim() || raw.trimStart().startsWith("#")) continue;
    if (/^\s/.test(raw)) {
      const i = raw.indexOf(":");
      expect(i, `header line without a colon: ${raw}`).toBeGreaterThan(0);
      out[current][raw.slice(0, i).trim()] = raw.slice(i + 1).trim();
    } else {
      current = raw.trim();
      out[current] ??= {};
    }
  }
  return out;
}

describe("_headers cache policy", () => {
  const parsed = parseHeaders(renderHeaders());

  it("caches the Pyodide runtime and wheels immutably for a year", () => {
    expect(parsed["/pyodide/*"]["Cache-Control"]).toBe("public, max-age=31536000, immutable");
  });

  it("caches the vendored exlibris bundle immutably", () => {
    expect(parsed["/exlibris-py.js"]["Cache-Control"]).toContain("immutable");
    expect(parsed["/exlibris-py.css"]["Cache-Control"]).toContain("immutable");
    expect(parsed["/plotly.min.js"]["Cache-Control"]).toContain("immutable");
  });

  // The shell carries __VIEWER_CONFIG__ and the data: URLs of small baked files. Caching it
  // long-term is how a redeploy becomes invisible to everyone who already visited.
  it("never long-term caches the shell, the baked files or the worker script", () => {
    for (const p of ["/", "/index.html", "/files/*", "/sw.js"]) {
      expect(parsed[p]["Cache-Control"], p).toBe("no-cache");
      expect(parsed[p]["Cache-Control"], p).not.toContain("max-age=31536000");
    }
  });

  it("uses only host-portable leading-path patterns (no mid-path or suffix globs)", () => {
    for (const r of headerRules()) {
      expect(r.path.startsWith("/"), r.path).toBe(true);
      const star = r.path.indexOf("*");
      // Cloudflare Pages only supports a trailing splat; `/*.whl` would silently never match.
      expect(star === -1 || star === r.path.length - 1, r.path).toBe(true);
    }
  });

  it("documents that GitHub Pages ignores the file", () => {
    expect(renderHeaders()).toMatch(/GitHub Pages/);
  });

  it("writes _headers into the out dir, byte-identical to the rendered text", () => {
    const out = mkdtempSync(path.join(tmpdir(), "hdrs-"));
    const p = writeHeaders(out);
    expect(p).toBe(path.join(out, "_headers"));
    expect(readFileSync(p, "utf8")).toBe(renderHeaders());
  });
});
