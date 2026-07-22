import { describe, it, expect, beforeEach } from "vitest";
import { sha256hex, cacheGet, cachePut } from "../../src/offline/cache";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

describe("cache", () => {
  beforeEach(() => { process.env.XDG_CACHE_HOME = mkdtempSync(path.join(tmpdir(), "cache-")); });
  it("computes 64-hex sha256", () => {
    expect(sha256hex(Buffer.from("abc"))).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  });
  it("returns null on miss, then hits after put (hash-verified)", () => {
    const bytes = Buffer.from("wheel-bytes");
    const sha = sha256hex(bytes);
    expect(cacheGet("314.0.2", "pkg-1.0-none-any.whl", sha)).toBeNull();
    cachePut("314.0.2", "pkg-1.0-none-any.whl", bytes);
    expect(cacheGet("314.0.2", "pkg-1.0-none-any.whl", sha)).toEqual(bytes);
  });
  it("treats a hash mismatch as a miss", () => {
    cachePut("314.0.2", "x.whl", Buffer.from("aaa"));
    expect(cacheGet("314.0.2", "x.whl", sha256hex(Buffer.from("bbb")))).toBeNull();
  });
});
