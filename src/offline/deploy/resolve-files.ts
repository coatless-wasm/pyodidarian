import { readFileSync, globSync, statSync } from "node:fs";
import path from "node:path";
import type { DeployConfig } from "../config";

export interface ResolvedFile { name: string; bytes: Buffer }

/**
 * Files under `name`, project-relative, if it is a directory; otherwise `name` itself.
 *
 * `files.include` accepts a directory the way webrarian's does, so `data/` means the data
 * directory's contents. Without this a directory match reached readFileSync and the build died
 * with a bare "EISDIR: illegal operation on a directory".
 */
function expandDirectory(name: string, cwd: string): string[] {
  const abs = path.resolve(cwd, name);
  if (!statSync(abs).isDirectory()) return [name];
  return globSync("**/*", { cwd: abs })
    .map(String)
    .filter((rel) => statSync(path.join(abs, rel)).isFile())
    .map((rel) => path.join(name, rel).split(path.sep).join("/"));
}

function assertSafeName(name: string): void {
  const norm = path.normalize(name);
  if (path.isAbsolute(name) || norm === ".." || norm.startsWith(".." + path.sep) || norm.startsWith("../")) {
    throw new Error(`deploy config: file name "${name}" escapes the mount point.`);
  }
}

export function resolveDeployFiles(cfg: DeployConfig, cwd: string): ResolvedFile[] {
  if (cfg.app && cfg.files.length) {
    throw new Error("deploy config: set either `files` or `app`, not both.");
  }
  if (cfg.app) {
    const entries = JSON.parse(readFileSync(path.resolve(cwd, cfg.app), "utf8")) as
      { name: string; content: string; type: string }[];
    return entries.map((e) => {
      assertSafeName(e.name);
      return {
        name: e.name,
        bytes: e.type === "binary" ? Buffer.from(e.content, "base64") : Buffer.from(e.content, "utf8"),
      };
    });
  }
  const excluded = new Set(
    cfg.exclude.flatMap((p) => globSync(p, { cwd }).map(String)),
  );
  const seen = new Map<string, Buffer>();
  for (const pat of cfg.files) {
    const matches = globSync(pat, { cwd }).map(String);
    const names = matches.length ? matches : [pat]; // exact path that isn't a glob
    for (const matched of names) {
      assertSafeName(matched);
      if (excluded.has(matched)) continue;
      // A missing exact path must still throw here rather than in expandDirectory's stat.
      const abs = path.resolve(cwd, matched);
      if (!matches.length) { seen.set(matched, readFileSync(abs)); continue; }
      for (const name of expandDirectory(matched, cwd)) {
        if (excluded.has(name)) continue;
        seen.set(name, readFileSync(path.resolve(cwd, name)));
      }
    }
  }
  // An empty (or absent) `files` list is a valid, deliberate "bare REPL" deploy — no starter
  // files, just the engine + whatever `requirements` installs. Only complain when `files` was
  // actually populated but nothing on disk matched it (a genuine misconfiguration).
  if (cfg.files.length > 0 && seen.size === 0) {
    throw new Error(`deploy config: no files matched ${JSON.stringify(cfg.files)}`);
  }
  return [...seen].map(([name, bytes]) => ({ name, bytes }));
}
