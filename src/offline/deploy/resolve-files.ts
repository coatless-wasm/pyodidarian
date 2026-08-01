import { readFileSync, globSync } from "node:fs";
import path from "node:path";
import type { DeployConfig } from "../config";

export interface ResolvedFile { name: string; bytes: Buffer }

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
    for (const name of names) {
      assertSafeName(name);
      if (excluded.has(name)) continue;
      const abs = path.resolve(cwd, name);
      seen.set(name, readFileSync(abs)); // throws if a declared exact path is missing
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
