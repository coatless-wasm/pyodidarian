import type { ViewerFile } from "viewer-core";
export type DeployGlobal = {
  files: ViewerFile[]; autoRun: string[]; allowUrlOverride: boolean; panels?: Record<string, boolean>;
};
// urlHasCode == (parseViewerUrl(...).items !== undefined): true only when the #code= payload DECODED.
export function chooseSource(urlHasCode: boolean, deploy?: DeployGlobal): "url" | "baked" {
  if (!deploy) return "url";
  return urlHasCode && deploy.allowUrlOverride ? "url" : "baked";
}
