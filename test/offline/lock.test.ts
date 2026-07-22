import { describe, it, expect } from "vitest";
import { buildExtendedLock } from "../../src/offline/lock";
import type { PyodideLock, LockPackage } from "../../src/offline/lock-types";

const entry = (o: Partial<LockPackage>): LockPackage => ({
  name: "x", version: "1", file_name: "x.whl", package_type: "package",
  install_dir: "site", sha256: "a".repeat(64), imports: [], depends: [], ...o,
});
const src: PyodideLock = {
  info: { abi_version: "2026_0", arch: "wasm32" } as any,
  packages: {
    numpy: entry({ name: "numpy", file_name: "numpy.whl", imports: ["numpy"] }),
    pandas: entry({ name: "pandas", file_name: "pandas.whl", imports: ["pandas"], depends: ["numpy"] }),
  },
};

describe("buildExtendedLock", () => {
  it("keeps info verbatim + only the resolved closure, adds synthesized pypi entries", () => {
    const wheels = [
      { fileName: "pandas.whl", bytes: Buffer.alloc(0), sha256: "b".repeat(64), entry: src.packages.pandas },
      { fileName: "numpy.whl", bytes: Buffer.alloc(0), sha256: "c".repeat(64), entry: src.packages.numpy },
      { fileName: "plotly.whl", bytes: Buffer.alloc(0), sha256: "d".repeat(64),
        entry: entry({ name: "plotly", file_name: "plotly.whl", imports: ["plotly"] }) },
    ];
    const lock = buildExtendedLock(src, wheels);
    expect(lock.info).toEqual(src.info);
    expect(Object.keys(lock.packages).sort()).toEqual(["numpy", "pandas", "plotly"]);
    expect(lock.packages.plotly.imports).toEqual(["plotly"]);
  });
  it("throws when a kept package's depends target is missing from the closure", () => {
    const wheels = [
      { fileName: "pandas.whl", bytes: Buffer.alloc(0), sha256: "b".repeat(64), entry: src.packages.pandas },
    ]; // pandas depends numpy, but numpy not vendored
    expect(() => buildExtendedLock(src, wheels)).toThrow(/numpy/);
  });
});
