import { cacheGet, cachePut, sha256hex } from "./cache";

type FetchLike = (url: string) => Promise<{ ok: boolean; arrayBuffer(): Promise<ArrayBuffer> }>;

export async function downloadWheel(
  fileName: string, sha256: string, sources: string[], version: string,
  fetchImpl: FetchLike = globalThis.fetch as unknown as FetchLike,
): Promise<Buffer> {
  const hit = cacheGet(version, fileName, sha256);
  if (hit) return hit;
  const tried: string[] = [];
  for (const src of sources) {
    const url = src.endsWith("/") ? src + fileName : `${src}/${fileName}`;
    tried.push(url);
    try {
      const res = await fetchImpl(url);
      if (!res.ok) continue;
      const buf = Buffer.from(await res.arrayBuffer());
      if (sha256 && sha256hex(buf) !== sha256) continue;
      cachePut(version, fileName, buf);
      return buf;
    } catch { /* try next source */ }
  }
  throw new Error(`Could not fetch ${fileName} from any source. Tried:\n  ${tried.join("\n  ")}`);
}
