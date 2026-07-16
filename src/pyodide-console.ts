import type { PyodideInterface } from "pyodide";

declare global {
  interface Window {
    loadPyodide: (config: {
      indexURL: string;
      stdout?: (msg: string) => void;
      stderr?: (msg: string) => void;
    }) => Promise<PyodideInterface>;
  }
  interface Document {
    pyodideMplTarget?: HTMLElement;
  }
}

export interface TerminalInterface {
  println: (msg: string) => void;
  write: (msg: string) => void;
  read: (prompt: string) => Promise<string>;
  clear: () => void;
}

export interface PlotInterface {
  newPlot: () => void;
  drawImage: (img: ImageBitmap) => void;
}

export interface FilesInterface {
  refreshFilesystem: () => Promise<void>;
  openFileInEditor: (path: string, content: string) => void;
  isFileOpen: (path: string) => boolean;
  getOpenFilePaths: () => string[];
}

export interface PyodideConsole {
  pyodide: PyodideInterface;
  writeConsole: (code: string, echoLines?: boolean) => Promise<void>;
  complete: (line: string) => string[];
  interrupt: () => void;
  isReady: () => boolean;
  interruptAvailable: boolean;
}

const PYODIDE_CDN = "https://cdn.jsdelivr.net/pyodide/v0.26.1/full/";

let pyodideReadyResolve: (() => void) | null = null;
let pyodideReady = false;

export async function loadPyodideScript(): Promise<void> {
  return new Promise((resolve, reject) => {
    if (window.loadPyodide) {
      resolve();
      return;
    }

    const script = document.createElement("script");
    script.src = `${PYODIDE_CDN}pyodide.js`;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Failed to load Pyodide"));
    document.head.appendChild(script);
  });
}

export async function initPyConsole(
  terminalInterface: TerminalInterface,
  plotInterface: PlotInterface,
  packages: string[] = []
): Promise<PyodideConsole> {
  // Load Pyodide script
  await loadPyodideScript();

  // Initialize Pyodide
  const pyodide = await window.loadPyodide({
    indexURL: PYODIDE_CDN,
    stdout: (msg: string) => {
      terminalInterface.write(msg + "\r\n");
    },
    stderr: (msg: string) => {
      terminalInterface.write(`\x1b[31m${msg}\x1b[0m\r\n`);
    },
  });

  // Set up interrupt buffer for Ctrl+C (requires COOP/COEP headers)
  let interruptBuffer: Uint8Array | null = null;
  if (typeof SharedArrayBuffer !== "undefined") {
    try {
      interruptBuffer = new Uint8Array(new SharedArrayBuffer(1));
      pyodide.setInterruptBuffer(interruptBuffer);
    } catch {
      console.warn("SharedArrayBuffer not available, Ctrl+C interrupt disabled");
    }
  } else {
    console.warn("SharedArrayBuffer not available, Ctrl+C interrupt disabled");
  }

  // Install packages if specified
  if (packages.length > 0) {
    terminalInterface.write("Installing packages...\n");
    await pyodide.loadPackage("micropip");
    const micropip = pyodide.pyimport("micropip");
    for (const pkg of packages) {
      try {
        terminalInterface.write(`  Installing ${pkg}...\n`);
        await micropip.install(pkg);
      } catch (err) {
        terminalInterface.write(`\x1b[31m  Failed to install ${pkg}: ${err}\x1b[0m\n`);
      }
    }
    micropip.destroy();
  }

  // Set up matplotlib with the Pyodide backend
  await pyodide.loadPackage("matplotlib");
  await pyodide.runPythonAsync(`
import matplotlib
matplotlib.use('module://matplotlib_pyodide.wasm_backend')
import matplotlib.pyplot as plt
`);

  // Set up auto-install import hook
  await pyodide.loadPackage("micropip");
  await pyodide.runPythonAsync(`
import sys
import importlib

class _AutoInstallFinder:
    """Import hook that automatically installs missing packages via micropip."""

    def find_module(self, fullname, path=None):
        # Only handle top-level packages
        if '.' in fullname:
            return None
        # Check if already available
        if fullname in sys.modules:
            return None
        # Return self as the loader to trigger load_module
        return self

    def load_module(self, fullname):
        # If already loaded, return it
        if fullname in sys.modules:
            return sys.modules[fullname]

        # Try to install via micropip
        import micropip
        import asyncio

        try:
            # Get the event loop and install
            loop = asyncio.get_event_loop()
            loop.run_until_complete(micropip.install(fullname, keep_going=True))

            # Now try the normal import
            return importlib.import_module(fullname)
        except Exception:
            # If install fails, let the normal import machinery handle the error
            raise ImportError(f"No module named '{fullname}'")

# Install the hook at the beginning of meta_path
sys.meta_path.insert(0, _AutoInstallFinder())
`);

  // Set up a basic REPL environment
  await pyodide.runPythonAsync(`
import sys
import io

# Set up a basic REPL environment
class _ReplHelper:
    def __init__(self):
        self.buffer = ""
        self._incomplete = False

    def push(self, line):
        """Push a line to the console and execute if complete."""
        if self.buffer:
            self.buffer += "\\n" + line
        else:
            self.buffer = line

        try:
            code = compile(self.buffer, "<stdin>", "exec")
            self._incomplete = False
        except SyntaxError as e:
            if "unexpected EOF" in str(e) or "EOF while scanning" in str(e):
                self._incomplete = True
                return True  # Need more input
            else:
                self._incomplete = False
                self.buffer = ""
                raise
        except:
            self._incomplete = False
            self.buffer = ""
            raise

        # Execute the code
        try:
            exec(code, globals())
        finally:
            self.buffer = ""

        return False  # Complete

    def is_incomplete(self):
        return self._incomplete

_repl_helper = _ReplHelper()
`);

  // Set up autocomplete (rlcompleter works without readline in Pyodide)
  await pyodide.runPythonAsync(`
import rlcompleter

_completer = rlcompleter.Completer(globals())

def _get_completions(text):
    completions = []
    i = 0
    while True:
        comp = _completer.complete(text, i)
        if comp is None:
            break
        completions.append(comp)
        i += 1
    return completions
`);

  pyodideReady = true;
  if (pyodideReadyResolve) {
    pyodideReadyResolve();
  }

  return {
    pyodide,
    interruptAvailable: interruptBuffer !== null,

    async writeConsole(code: string, echoLines = true): Promise<void> {
      try {
        // Echo the code before execution (for editor-run code)
        // Format like a standard Python REPL: >>> before each line
        // The REPL loop already has a >>> prompt displayed from readline.read(),
        // so for the first line we just append to it (no leading \r\n)
        if (echoLines) {
          const lines = code.split('\n');
          lines.forEach((line, i) => {
            if (i === 0) {
              // First line: append to existing prompt from readline.read()
              terminalInterface.write(`${line}\r\n`);
            } else if (line.trim()) {
              // Subsequent non-empty lines: show with continuation prompt
              terminalInterface.write(`... ${line}\r\n`);
            }
          });
        }

        // Try to compile and execute
        const result = await pyodide.runPythonAsync(`
try:
    _result = None
    _code = ${JSON.stringify(code)}

    # Try to compile as expression first
    try:
        _compiled = compile(_code, "<stdin>", "eval")
        _result = eval(_compiled)
    except SyntaxError:
        # Not an expression, try as statement
        _compiled = compile(_code, "<stdin>", "exec")
        exec(_compiled)

    # Print result if not None
    if _result is not None:
        print(repr(_result))
except Exception as e:
    import traceback
    traceback.print_exc()
`);
        // Show prompt after execution for editor-run code
        if (echoLines) {
          terminalInterface.write('>>> ');
        }
      } catch (err) {
        if (err instanceof Error) {
          terminalInterface.write(`\x1b[31m${err.message}\x1b[0m\n`);
        }
        if (echoLines) {
          terminalInterface.write('>>> ');
        }
      }
    },

    complete(line: string): string[] {
      try {
        const result = pyodide.runPython(`_get_completions(${JSON.stringify(line)})`);
        return result.toJs() as string[];
      } catch {
        return [];
      }
    },

    interrupt(): void {
      if (interruptBuffer) {
        interruptBuffer[0] = 2; // SIGINT
        setTimeout(() => {
          interruptBuffer![0] = 0;
        }, 100);
      }
    },

    isReady(): boolean {
      return pyodideReady;
    },
  };
}

export function waitForPyodide(): Promise<void> {
  if (pyodideReady) {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    pyodideReadyResolve = resolve;
  });
}
