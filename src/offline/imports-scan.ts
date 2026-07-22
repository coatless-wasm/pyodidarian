import { readFileSync } from "node:fs";
import type { PyodideLock } from "./lock-types";
import { buildImportMap } from "./lock-types";

// Match top-level `import x[.y]` / `from x[.y] import ...`; take the ROOT module.
const IMPORT_RE = /^\s*(?:import\s+([a-zA-Z0-9_]+)|from\s+([a-zA-Z0-9_]+))/;

export function scanImports(files: string[], lock: PyodideLock): string[] {
  const map = buildImportMap(lock);
  const out = new Set<string>();
  for (const file of files) {
    let text = "";
    try { text = readFileSync(file, "utf8"); } catch { continue; }
    for (const line of text.split("\n")) {
      const m = line.match(IMPORT_RE);
      const mod = m && (m[1] || m[2]);
      if (mod && map.has(mod)) out.add(map.get(mod)!);
    }
  }
  return [...out];
}
