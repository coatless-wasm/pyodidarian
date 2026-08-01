// test/deploy/build-caching.test.ts
import { describe, it, expect } from "vitest";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { parseCliOptions, shouldEmitServiceWorker, USAGE } from "../../build";
import { parseDeployConfig } from "../../src/offline/config";
import { listTree } from "../../src/deploy/service-worker";

describe("--service-worker flag", () => {
  it("is off unless asked for", () => {
    expect(shouldEmitServiceWorker(["node", "build.ts", "--deploy"])).toBe(false);
    expect(shouldEmitServiceWorker(["node", "build.ts", "--service-worker"])).toBe(true);
    expect(parseCliOptions([]).serviceWorker).toBe(false);
    expect(parseCliOptions(["--service-worker"]).serviceWorker).toBe(true);
  });

  it("is a known option (an unknown flag still errors) and is documented", () => {
    expect(() => parseCliOptions(["--service-workr"])).toThrow(/unknown option/);
    expect(USAGE).toContain("--service-worker");
  });
});

describe("serviceWorker deploy-config key", () => {
  const cfgDir = (yml: string) => {
    const d = mkdtempSync(path.join(tmpdir(), "swcfg-"));
    writeFileSync(path.join(d, "_pyodidarian.yml"), yml);
    return d;
  };

  it("defaults to off, and only `true` turns it on", () => {
    expect(parseDeployConfig([], cfgDir("files:\n  include: []\n")).serviceWorker).toBe(false);
    expect(parseDeployConfig([], cfgDir("build:\n  service-worker: true\n")).serviceWorker).toBe(true);
    // a truthy non-boolean must not be read as consent to install a worker on visitors
    expect(parseDeployConfig([], cfgDir("build:\n  service-worker: yes-please\n")).serviceWorker).toBe(false);
  });

  it("is also settable from the CLI flag", () => {
    expect(parseDeployConfig(["--service-worker"], cfgDir("files:\n  include: []\n")).serviceWorker).toBe(true);
  });
});

// A real build, no --deploy/--offline: fast (a couple of file copies) but exercises the same
// emit path as a full deploy, so the emitted file list is the contract being asserted.
describe("emitted file list", () => {
  const build = (extra: string[]): { dir: string; files: string[] } => {
    const dir = mkdtempSync(path.join(tmpdir(), "out-"));
    execFileSync("npx", ["tsx", "build.ts", "-o", dir, ...extra], {
      cwd: path.resolve(import.meta.dirname, "../.."), stdio: "pipe",
    });
    return { dir, files: listTree(dir) };
  };

  it("always ships _headers, and ships sw.js only with --service-worker", () => {
    const off = build([]);
    const on = build(["--service-worker"]);

    expect(off.files).toEqual(["_headers", "exlibris-py.css", "exlibris-py.js", "index.html"]);
    expect(on.files).toEqual(["_headers", "exlibris-py.css", "exlibris-py.js", "index.html", "sw.js"]);

    // the ONLY difference in the shipped page is the registration snippet
    const htmlOff = readFileSync(path.join(off.dir, "index.html"), "utf8");
    const htmlOn = readFileSync(path.join(on.dir, "index.html"), "utf8");
    expect(htmlOff).not.toContain("serviceWorker");
    expect(htmlOn).toContain(`navigator.serviceWorker.register("sw.js")`);
    expect(htmlOn.replace(/<script>if\("serviceWorker".*?<\/script>/s, "")).toBe(htmlOff);

    // and _headers is identical either way
    expect(readFileSync(path.join(on.dir, "_headers"), "utf8"))
      .toBe(readFileSync(path.join(off.dir, "_headers"), "utf8"));
  }, 120000);

  it("a later build without the flag takes the worker back out", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "out-"));
    const run = (extra: string[]) => execFileSync("npx", ["tsx", "build.ts", "-o", dir, ...extra], {
      cwd: path.resolve(import.meta.dirname, "../.."), stdio: "pipe",
    });
    run(["--service-worker"]);
    expect(listTree(dir)).toContain("sw.js");
    run([]);
    expect(listTree(dir)).not.toContain("sw.js");
    expect(readFileSync(path.join(dir, "index.html"), "utf8")).not.toContain("serviceWorker");
  }, 120000);
});
