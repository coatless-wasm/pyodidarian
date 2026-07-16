export interface FileData {
  name: string;
  content: string;
}

export interface UrlConfig {
  code: string | null;  // Legacy: single code string
  files: FileData[];    // New: array of files with names
  packages: string[];
  mode: {
    editor: boolean;
    terminal: boolean;
    files: boolean;
    plot: boolean;
  };
  autorun: boolean;
}

export function parseUrlConfig(): UrlConfig {
  const params = new URLSearchParams(window.location.search);

  // Parse code (base64 encoded)
  // Can be either a plain string (legacy) or JSON array of files
  let code: string | null = null;
  let files: FileData[] = [];
  const codeParam = params.get("code");
  if (codeParam) {
    try {
      const decoded = decodeURIComponent(escape(atob(codeParam)));
      // Try to parse as JSON file array
      try {
        const parsed = JSON.parse(decoded);
        if (Array.isArray(parsed) && parsed.length > 0 && parsed[0].name && parsed[0].content !== undefined) {
          files = parsed as FileData[];
        } else {
          // Not a valid file array, treat as plain code
          code = decoded;
        }
      } catch {
        // Not JSON, treat as plain code string
        code = decoded;
      }
    } catch {
      console.warn("Invalid base64 code parameter");
    }
  }

  // Parse packages (comma-separated)
  const packagesParam = params.get("packages");
  const packages = packagesParam
    ? packagesParam.split(",").map((p) => p.trim()).filter(Boolean)
    : [];

  // Parse mode (dash-separated panel names)
  const modeParam = params.get("mode");
  let mode = {
    editor: true,
    terminal: true,
    files: true,
    plot: true,
  };

  if (modeParam) {
    const panels = modeParam.toLowerCase().split("-");
    mode = {
      editor: panels.includes("editor"),
      terminal: panels.includes("terminal"),
      files: panels.includes("files"),
      plot: panels.includes("plot"),
    };
    // If no valid panels specified, show all
    if (!mode.editor && !mode.terminal && !mode.files && !mode.plot) {
      mode = { editor: true, terminal: true, files: true, plot: true };
    }
  }

  // Parse autorun
  const autorun = params.get("autorun") === "true";

  return { code, files, packages, mode, autorun };
}

export function encodeCode(code: string): string {
  return btoa(unescape(encodeURIComponent(code)));
}

export interface ShareOptions {
  files: FileData[];
  packages?: string[];
  mode?: {
    editor: boolean;
    terminal: boolean;
    files: boolean;
    plot: boolean;
  };
  autorun?: boolean;
}

export function buildShareUrl(options: ShareOptions): string {
  const url = new URL(window.location.origin + window.location.pathname);

  // Encode files as JSON array
  if (options.files.length > 0) {
    const filesJson = JSON.stringify(options.files);
    url.searchParams.set("code", encodeCode(filesJson));
  }

  // Add packages
  if (options.packages && options.packages.length > 0) {
    url.searchParams.set("packages", options.packages.join(","));
  }

  // Add mode if not all panels are enabled
  if (options.mode) {
    const enabledPanels: string[] = [];
    if (options.mode.editor) enabledPanels.push("editor");
    if (options.mode.terminal) enabledPanels.push("terminal");
    if (options.mode.files) enabledPanels.push("files");
    if (options.mode.plot) enabledPanels.push("plot");

    // Only add mode param if not all panels are enabled
    if (enabledPanels.length < 4) {
      url.searchParams.set("mode", enabledPanels.join("-"));
    }
  }

  // Add autorun
  if (options.autorun) {
    url.searchParams.set("autorun", "true");
  }

  return url.toString();
}
