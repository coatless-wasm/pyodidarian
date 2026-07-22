import JSZip from "jszip";

export async function extractPlotlyJs(wheelBytes: Buffer): Promise<Buffer | null> {
  const zip = await JSZip.loadAsync(wheelBytes);
  const f = zip.file("plotly/package_data/plotly.min.js");
  return f ? await f.async("nodebuffer") : null;
}
