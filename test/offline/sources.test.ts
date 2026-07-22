import { describe, it, expect, beforeEach } from "vitest";
import { downloadWheel } from "../../src/offline/sources";
import { sha256hex } from "../../src/offline/cache";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

describe("downloadWheel", () => {
  beforeEach(() => { process.env.XDG_CACHE_HOME = mkdtempSync(path.join(tmpdir(), "src-")); });
  const bytes = Buffer.from("real-wheel");
  const sha = sha256hex(bytes);
  const okResp = () => ({ ok: true, arrayBuffer: async () => bytes });

  it("tries sources in order, first hit wins, verifies sha256", async () => {
    const seen: string[] = [];
    const fetchImpl = async (url: string) => {
      seen.push(url);
      return url.startsWith("https://b/") ? okResp() : { ok: false, arrayBuffer: async () => Buffer.alloc(0) };
    };
    const buf = await downloadWheel("p.whl", sha, ["https://a/", "https://b/"], "314.0.2", fetchImpl as any);
    expect(buf).toEqual(bytes);
    expect(seen).toEqual(["https://a/p.whl", "https://b/p.whl"]);
  });

  it("throws naming the sources when none has it", async () => {
    const fetchImpl = async () => ({ ok: false, arrayBuffer: async () => Buffer.alloc(0) });
    await expect(downloadWheel("q.whl", sha, ["https://a/"], "314.0.2", fetchImpl as any))
      .rejects.toThrow(/q\.whl.*https:\/\/a\//s);
  });
});
