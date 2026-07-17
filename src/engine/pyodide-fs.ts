import type { PyodideInterface } from "pyodide";
import type { EngineFS } from "viewer-core";

export function makePyodideFs(py: PyodideInterface): EngineFS {
  const FS = (py as any).FS as any;

  function mkdirpSync(path: string): void {
    const parts = path.split("/").filter(Boolean);
    let cur = "";
    for (const p of parts) {
      cur += "/" + p;
      try {
        FS.mkdir(cur);
      } catch {
        /* exists */
      }
    }
  }

  function dirname(path: string): string {
    const idx = path.lastIndexOf("/");
    return idx <= 0 ? "/" : path.slice(0, idx);
  }

  function rmSync(path: string): void {
    const s = FS.stat(path);
    if (FS.isDir(s.mode)) {
      const entries = (FS.readdir(path) as string[]).filter((x) => x !== "." && x !== "..");
      for (const n of entries) {
        rmSync(path.replace(/\/$/, "") + "/" + n);
      }
      FS.rmdir(path);
    } else {
      FS.unlink(path);
    }
  }

  return {
    async readFile(path) {
      return FS.readFile(path) as Uint8Array;
    },
    async writeFile(path, data) {
      mkdirpSync(dirname(path));
      FS.writeFile(path, data);
    },
    async mkdirp(path) {
      mkdirpSync(path);
    },
    async readdir(path) {
      return (FS.readdir(path) as string[]).filter((n) => n !== "." && n !== "..");
    },
    async stat(path) {
      try {
        const s = FS.stat(path);
        return { isDir: FS.isDir(s.mode), size: s.size };
      } catch {
        return null;
      }
    },
    async exists(path) {
      try {
        FS.stat(path);
        return true;
      } catch {
        return false;
      }
    },
    async rm(path) {
      rmSync(path);
    },
    async rename(from, to) {
      mkdirpSync(dirname(to));
      FS.rename(from, to);
    },
    async cwd() {
      return py.runPython("import os; os.getcwd()") as string;
    },
  };
}
