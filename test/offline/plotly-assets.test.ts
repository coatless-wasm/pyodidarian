import { describe, it, expect } from "vitest";
import { extractPlotlyJs } from "../../src/offline/plotly-assets";
import JSZip from "jszip";

describe("extractPlotlyJs", () => {
  it("pulls plotly.min.js out of a plotly wheel zip", async () => {
    const zip = new JSZip();
    zip.file("plotly/package_data/plotly.min.js", "PLOTLYJS_BODY");
    zip.file("plotly/__init__.py", "x=1");
    const wheel = await zip.generateAsync({ type: "nodebuffer" });
    const js = await extractPlotlyJs(wheel);
    expect(js?.toString()).toBe("PLOTLYJS_BODY");
  });
  it("returns null when the wheel has no bundled js", async () => {
    const zip = new JSZip();
    zip.file("other/__init__.py", "x=1");
    expect(await extractPlotlyJs(await zip.generateAsync({ type: "nodebuffer" }))).toBeNull();
  });
});
