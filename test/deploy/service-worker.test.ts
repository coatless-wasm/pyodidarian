// test/deploy/service-worker.test.ts
import { describe, it, expect } from "vitest";
import { mkdirSync, mkdtempSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import {
  SW_FILENAME, SW_MARKER, computeBuildId, emitServiceWorker, listTree,
  registrationSnippet, removeGeneratedServiceWorker, renderServiceWorker,
} from "../../src/deploy/service-worker";

const HTML = "<head><title>x</title></head><body></body>";

/** A minimal built site. */
function site(files: Record<string, string> = {}): string {
  const dir = mkdtempSync(path.join(tmpdir(), "sw-"));
  writeFileSync(path.join(dir, "index.html"), HTML);
  writeFileSync(path.join(dir, "exlibris-py.js"), "// bundle");
  mkdirSync(path.join(dir, "pyodide"));
  writeFileSync(path.join(dir, "pyodide", "pyodide.asm.wasm"), "wasm");
  for (const [name, content] of Object.entries(files)) {
    mkdirSync(path.dirname(path.join(dir, name)), { recursive: true });
    writeFileSync(path.join(dir, name), content);
  }
  return dir;
}

describe("computeBuildId", () => {
  it("is stable across identical trees and changes when any byte changes", () => {
    const a = site();
    const b = site();
    expect(computeBuildId(a)).toBe(computeBuildId(b));

    writeFileSync(path.join(b, "pyodide", "pyodide.asm.wasm"), "wasm!");
    expect(computeBuildId(b)).not.toBe(computeBuildId(a));
  });

  it("changes when a file is added or renamed, even at identical total bytes", () => {
    const a = site({ "pyodide/x.whl": "ab" });
    const b = site({ "pyodide/y.whl": "ab" });
    expect(computeBuildId(a)).not.toBe(computeBuildId(b));

    const c = site();
    const before = computeBuildId(c);
    writeFileSync(path.join(c, "pyodide", "extra.whl"), "");
    expect(computeBuildId(c)).not.toBe(before);
  });

  // Otherwise each build's id would be a function of the previous build's id, and an
  // unchanged rebuild would keep rotating the cache and re-downloading the runtime.
  it("ignores its own emitted output, so rebuilding is idempotent", () => {
    const dir = site();
    const first = computeBuildId(dir);
    emitServiceWorker(dir); // writes sw.js AND rewrites index.html with the registration
    expect(computeBuildId(dir)).toBe(first);
    expect(emitServiceWorker(dir).buildId).toBe(first);
  });

  it("still rotates when a cached subresource changes under an unchanged shell", () => {
    const dir = site({ "pyodide/numpy-1.0-py3-none-any.whl": "v1" });
    const before = computeBuildId(dir);
    writeFileSync(path.join(dir, "pyodide", "numpy-1.0-py3-none-any.whl"), "v2");
    expect(computeBuildId(dir)).not.toBe(before);
  });

  it("is a short hex id", () => {
    expect(computeBuildId(site())).toMatch(/^[0-9a-f]{16}$/);
  });
});

describe("listTree", () => {
  it("returns sorted posix-relative paths for regular files only", () => {
    expect(listTree(site({ "files/a.py": "x" }))).toEqual([
      "exlibris-py.js", "files/a.py", "index.html", "pyodide/pyodide.asm.wasm",
    ]);
  });
});

describe("renderServiceWorker", () => {
  const src = renderServiceWorker("deadbeefdeadbeef");

  it("keys the cache to the build id", () => {
    expect(src).toContain(`var CACHE = "${SW_MARKER}-deadbeefdeadbeef";`);
  });

  it("rejects a build id that is not hex (it is spliced into a JS string literal)", () => {
    expect(() => renderServiceWorker('a";alert(1);//')).toThrow(/invalid build id/);
    expect(() => renderServiceWorker("")).toThrow(/invalid build id/);
  });

  // The whole point of --offline is a deploy that makes zero external requests. A worker
  // that precaches a manifest, or that touches another origin, would break that guarantee.
  it("introduces no egress: no precache list and no cross-origin handling", () => {
    expect(src).toContain("if (url.origin !== self.location.origin) return;");
    expect(src).not.toMatch(/https?:\/\/(?!\S*example)/); // no hardcoded remote URL anywhere
    expect(src).not.toMatch(/cache\.addAll|caches\.addAll/); // no precache manifest
    // every fetch() call takes the request the page already made, never a URL of our own
    const args = src.split(/[^.\w]fetch\(/).slice(1);
    expect(args.length).toBe(2);
    for (const a of args) {
      expect(a.startsWith("req)") || a.startsWith("revalidating(req))"), a.slice(0, 40)).toBe(true);
    }
  });

  it("only ever handles same-origin GETs, and never caches a partial response", () => {
    expect(src).toContain(`if (req.method !== "GET") return;`);
    expect(src).toContain(`if (req.headers.has("range")) return;`);
    expect(src).toContain("res.status === 200");
    expect(src).toContain(`!res.headers.has("content-range")`);
  });

  it("cache-firsts the immutable runtime and network-firsts the shell", () => {
    expect(src).toContain("if (isImmutable(rel)) { event.respondWith(cacheFirst(event)); return; }");
    expect(src).toMatch(/isShell\(rel\)\) \{ event\.respondWith\(networkFirst\(event\)\)/);
  });

  it("drops caches from other builds on activate", () => {
    expect(src).toContain("caches.delete(n)");
    expect(src).toContain(`n !== CACHE`);
  });

  // A cache-storage miss must be able to beat the `immutable` header _headers sets, or the
  // two layers disagree after a redeploy and the browser keeps serving the old runtime.
  it("revalidates on a cache miss instead of trusting the immutable header", () => {
    expect(src).toContain(`new Request(req, { cache: "no-cache" })`);
  });

  it("is syntactically valid JavaScript", () => {
    // new Function() parses without executing; a syntax error in the template throws here.
    expect(() => new Function(src)).not.toThrow();
  });
});

describe("emitServiceWorker", () => {
  it("writes sw.js and registers it from index.html with a relative URL", () => {
    const dir = site();
    const { path: p, buildId } = emitServiceWorker(dir);
    expect(p).toBe(path.join(dir, SW_FILENAME));
    const sw = readFileSync(p, "utf8");
    expect(sw.startsWith(`// ${SW_MARKER}`)).toBe(true);
    expect(sw).toContain(buildId);
    const html = readFileSync(path.join(dir, "index.html"), "utf8");
    expect(html).toContain(`navigator.serviceWorker.register("sw.js")`);
    // relative, never "/sw.js": a project site lives under https://user.github.io/repo/
    expect(html).not.toContain(`register("/sw.js")`);
    expect(html.indexOf("serviceWorker")).toBeLessThan(html.indexOf("</head>"));
  });

  it("does not stack duplicate registrations when re-run over its own output", () => {
    const dir = site();
    emitServiceWorker(dir);
    emitServiceWorker(dir);
    const html = readFileSync(path.join(dir, "index.html"), "utf8");
    expect(html.split(registrationSnippet()).length - 1).toBe(1);
  });

  it("fails loudly when the host page has no </head>", () => {
    const dir = site();
    writeFileSync(path.join(dir, "index.html"), "<p>no head</p>");
    expect(() => emitServiceWorker(dir)).toThrow(/no <\/head>/);
  });
});

describe("removeGeneratedServiceWorker", () => {
  it("removes a worker left by an earlier --service-worker build", () => {
    const dir = site();
    emitServiceWorker(dir);
    expect(removeGeneratedServiceWorker(dir)).toBe(true);
    expect(existsSync(path.join(dir, SW_FILENAME))).toBe(false);
  });

  // The out dir is the user's; a hand-written sw.js there is not ours to delete.
  it("leaves a foreign sw.js alone", () => {
    const dir = site();
    writeFileSync(path.join(dir, SW_FILENAME), "// my own worker\n");
    expect(removeGeneratedServiceWorker(dir)).toBe(false);
    expect(readFileSync(path.join(dir, SW_FILENAME), "utf8")).toBe("// my own worker\n");
  });

  it("is a no-op when there is no worker", () => {
    expect(removeGeneratedServiceWorker(site())).toBe(false);
  });
});
