// `lib/pyodidarian.js` is a build artifact that is also committed, because `bin/pyodidarian.js`
// executes it - installing the package must not require a compile step. That combination is a
// trap: edit `src/` or `build.ts`, forget `npm run compile`, and every test still passes while
// the CLI users actually run keeps the old behaviour. It happened - a shipped bundle predated
// the `_headers` and service-worker work and silently omitted both.
//
// So recompile here and compare. A failure means only that the committed bundle is behind:
// run `npm run compile` and commit the result.

import { describe, it, expect } from "vitest";
import { execFileSync } from "node:child_process";
import { readFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const root = path.resolve(new URL(".", import.meta.url).pathname, "..");

/**
 * The real `compile` script, with its outfile redirected. Reading it back rather than repeating
 * the flags keeps the guard honest: change how the bundle is built and this follows.
 */
function compileArgs(outfile: string): string[] {
  const pkg = JSON.parse(readFileSync(path.join(root, "package.json"), "utf8"));
  const script: string = pkg.scripts.compile;
  const args = script.split(/\s+/).slice(1); // drop the leading "esbuild"
  const i = args.findIndex((a) => a.startsWith("--outfile="));
  if (i === -1) throw new Error("the compile script no longer has an --outfile; update this test");
  args[i] = `--outfile=${outfile}`;
  return args;
}

describe("committed CLI bundle", () => {
  it("matches a fresh compile of the current sources", () => {
    const out = path.join(mkdtempSync(path.join(tmpdir(), "pyodidarian-compile-")), "pyodidarian.js");
    execFileSync(path.join(root, "node_modules/.bin/esbuild"), compileArgs(out), { cwd: root });

    const fresh = readFileSync(out, "utf8");
    const committed = readFileSync(path.join(root, "lib/pyodidarian.js"), "utf8");

    // Report where they diverge rather than the sizes: an edit that keeps the byte count makes
    // "37729 vs 37729" read like a passing test. Never diff the two - it is a 37 KB bundle.
    let at = 0;
    while (at < fresh.length && fresh[at] === committed[at]) at++;
    expect(
      fresh === committed ||
        `lib/pyodidarian.js is stale - it stops matching a fresh compile at byte ${at}. ` +
          "Run `npm run compile` and commit the result.",
    ).toBe(true);
  });
});
