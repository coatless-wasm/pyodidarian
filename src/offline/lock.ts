import type { PyodideLock } from "./lock-types";
import { normalizeName } from "./lock-types";
import type { ResolvedWheel } from "./resolve";

export function buildExtendedLock(sourceLock: PyodideLock, wheels: ResolvedWheel[]): PyodideLock {
  const packages: PyodideLock["packages"] = {};
  for (const w of wheels) {
    packages[normalizeName(w.entry.name)] = { ...w.entry, sha256: w.sha256, file_name: w.fileName };
  }
  // Gate: every depends target must be present (loadPackage is closure-strict).
  for (const key of Object.keys(packages)) {
    for (const dep of packages[key].depends) {
      if (!packages[normalizeName(dep)]) {
        throw new Error(`Closure incomplete: '${key}' depends on '${dep}', not vendored.`);
      }
    }
  }
  return { info: sourceLock.info, packages };
}
