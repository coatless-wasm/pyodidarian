import { describe, it, expect } from "vitest";
// @ts-expect-error -- plain JS dev server, no types
import { handleRequest } from "../server.js";

// Minimal ServerResponse mock: captures status/headers/body, resolves when end() is called.
function fakeRes() {
  let resolve: () => void;
  const done = new Promise<void>((r) => (resolve = r));
  const res = {
    statusCode: 0,
    headers: {} as Record<string, string>,
    body: undefined as unknown,
    setHeader(k: string, v: string) { this.headers[k.toLowerCase()] = v; },
    writeHead(code: number, hdrs?: Record<string, string>) {
      this.statusCode = code;
      for (const [k, v] of Object.entries(hdrs ?? {})) this.headers[k.toLowerCase()] = v;
    },
    end(body?: unknown) { this.body = body; resolve(); },
  };
  return { res, done };
}
async function request(url: string) {
  const { res, done } = fakeRes();
  handleRequest({ url }, res);
  await done;
  return res;
}

describe("dev server request handler", () => {
  it("does NOT 500 on a long ?code= share URL (the ENAMETOOLONG regression)", async () => {
    const res = await request("/?code=" + "A".repeat(500));
    // The query is stripped and resolved to index.html; never a 500 from treating the whole
    // query as a filename.
    expect(res.statusCode).not.toBe(500);
    expect([200, 404]).toContain(res.statusCode);
  });

  it("sets COOP/COEP + no-store headers", async () => {
    const res = await request("/");
    expect(res.headers["cross-origin-opener-policy"]).toBe("same-origin");
    expect(res.headers["cross-origin-embedder-policy"]).toBe("require-corp");
    expect(res.headers["cache-control"]).toBe("no-store");
  });

  it("resolves an asset path even with a cache-busting query", async () => {
    const res = await request("/app.js?v=1");
    expect(res.statusCode).not.toBe(500);
  });

  it("blocks directory traversal with 403", async () => {
    const res = await request("/../package.json");
    expect(res.statusCode).toBe(403);
  });
});
