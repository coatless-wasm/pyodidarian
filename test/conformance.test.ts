import { loadPyodide } from "pyodide";
import { runEngineConformance } from "viewer-core";
import { PyodideEngineDriver } from "../src/engine/pyodide-driver";

// Boot Pyodide once and reuse it; boot() on the driver is idempotent so runEngineConformance's
// per-test boot() calls are cheap after the first.
let shared: Awaited<ReturnType<typeof loadPyodide>> | undefined;
runEngineConformance(() => new PyodideEngineDriver({ loadPyodide: async (o) => (shared ??= await loadPyodide(o)) }));
