import { readFileSync, globSync } from "node:fs";
import path from "node:path";
import type { DeployConfig } from "../config";

export interface ResolvedFile { name: string; bytes: Buffer }

export function resolveDeployFiles(cfg: DeployConfig, cwd: string): ResolvedFile[] {
  if (cfg.app && cfg.files.length) {
    throw new Error("deploy config: set either `files` or `app`, not both.");
  }
  if (cfg.app) {
    const entries = JSON.parse(readFileSync(path.resolve(cwd, cfg.app), "utf8")) as
      { name: string; content: string; type: string }[];
    return entries.map((e) => ({
      name: e.name,
      bytes: e.type === "binary" ? Buffer.from(e.content, "base64") : Buffer.from(e.content, "utf8"),
    }));
  }
  const excluded = new Set(
    cfg.exclude.flatMap((p) => globSync(p, { cwd }).map(String)),
  );
  const seen = new Map<string, Buffer>();
  for (const pat of cfg.files) {
    const matches = globSync(pat, { cwd }).map(String);
    const names = matches.length ? matches : [pat]; // exact path that isn't a glob
    for (const name of names) {
      if (excluded.has(name)) continue;
      const abs = path.resolve(cwd, name);
      seen.set(name, readFileSync(abs)); // throws if a declared exact path is missing
    }
  }
  if (seen.size === 0) throw new Error(`deploy config: no files matched ${JSON.stringify(cfg.files)}`);
  return [...seen].map(([name, bytes]) => ({ name, bytes }));
}
