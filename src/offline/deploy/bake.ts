import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { ViewerFile } from "@coatless-wasm/exlibris";
import type { DeployConfig } from "../config";
import type { ResolvedFile } from "./resolve-files";

export interface BakeResult { files: ViewerFile[]; autoRun: string[]; sourcePyPaths: string[] }

const TEXT_DATAURL_MAX = 64 * 1024; // small text -> data: URL; larger/binary -> real asset

function isBinary(bytes: Buffer): boolean {
  // Routing heuristic, not a correctness guarantee: a NUL byte routes to a raw asset instead
  // of a text data: URL. Byte fidelity is preserved on both paths regardless.
  return bytes.includes(0);
}

export function bake(resolved: ResolvedFile[], cfg: DeployConfig, distDir: string): BakeResult {
  const filesDir = path.join(distDir, "files");
  const files: ViewerFile[] = [];
  const sourcePyPaths: string[] = [];
  const byName = new Map<string, string>(); // name -> vfsPath

  for (const f of resolved) {
    const vfsPath = `${cfg.mountPoint}/${f.name}`;
    byName.set(f.name, vfsPath);
    const binary = isBinary(f.bytes);
    let fetchPath: string;
    if (!binary && f.bytes.length <= TEXT_DATAURL_MAX) {
      fetchPath = `data:text/plain;base64,${f.bytes.toString("base64")}`;
    } else {
      mkdirSync(path.dirname(path.join(filesDir, f.name)), { recursive: true });
      writeFileSync(path.join(filesDir, f.name), f.bytes); // raw bytes, streamed at runtime
      fetchPath = `files/${f.name}`;
    }
    files.push({ name: f.name, "vfs-path": vfsPath, "fetch-path": fetchPath, "is-entry": f.name === cfg.entry });
    if (f.name.endsWith(".py")) sourcePyPaths.push(vfsPath);
  }

  // Roles: assert entry/autorun name real files; the shell fails these silently otherwise.
  if (cfg.entry && !byName.has(cfg.entry)) {
    throw new Error(`deploy config: entry "${cfg.entry}" matches no resolved file.`);
  }
  const autoRun = cfg.autorun.map((n) => {
    const vfs = byName.get(n);
    if (!vfs) throw new Error(`deploy config: autorun "${n}" matches no resolved file.`);
    return vfs;
  });
  return { files, autoRun, sourcePyPaths };
}
