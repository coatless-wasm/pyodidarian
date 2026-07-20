import http from "http";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PORT = process.env.PORT || 8000;
const DIST_DIR = path.join(__dirname, "dist");

const MIME_TYPES = {
  ".html": "text/html",
  ".js": "application/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
  ".wasm": "application/wasm",
};

// Exported so it can be unit-tested (see test/server.test.ts) without opening a socket.
export function handleRequest(req, res) {
  // Required headers for SharedArrayBuffer (Pyodide interrupt support)
  res.setHeader("Cross-Origin-Opener-Policy", "same-origin");
  res.setHeader("Cross-Origin-Embedder-Policy", "require-corp");
  // Dev server: never cache the locally-served bundle so a rebuild is always picked up
  // (the Pyodide runtime is loaded from a CDN with its own caching, so this is fast).
  res.setHeader("Cache-Control", "no-store");

  // Strip the query string (and percent-decode) before resolving to a file. Otherwise a
  // request like "/?code=<long base64>" is treated as a filename: it is not "/", so the
  // server tries to open a file whose name is the whole query, which blows past the OS
  // filename limit and fails with ENAMETOOLONG (a 500) instead of falling back to the app.
  let urlPath;
  try {
    urlPath = decodeURIComponent((req.url || "/").split("?")[0]);
  } catch {
    urlPath = "/";
  }
  let filePath = path.join(DIST_DIR, urlPath === "/" ? "index.html" : urlPath);

  // Security: prevent directory traversal
  if (!filePath.startsWith(DIST_DIR)) {
    res.writeHead(403);
    res.end("Forbidden");
    return;
  }

  const ext = path.extname(filePath).toLowerCase();
  const contentType = MIME_TYPES[ext] || "application/octet-stream";

  fs.readFile(filePath, (err, content) => {
    if (err) {
      if (err.code === "ENOENT" || err.code === "ENAMETOOLONG" || err.code === "EISDIR") {
        // Try index.html for SPA routing
        fs.readFile(path.join(DIST_DIR, "index.html"), (err2, content2) => {
          if (err2) {
            res.writeHead(404);
            res.end("Not Found");
          } else {
            res.writeHead(200, { "Content-Type": "text/html" });
            res.end(content2);
          }
        });
      } else {
        res.writeHead(500);
        res.end("Server Error");
      }
    } else {
      res.writeHead(200, { "Content-Type": contentType });
      res.end(content);
    }
  });
}

// Only open a socket when run directly (`node server.js`), not when imported by a test.
if (process.argv[1] === __filename) {
  http.createServer(handleRequest).listen(PORT, () => {
    console.log(`Server running at http://localhost:${PORT}/`);
    console.log("Press Ctrl+C to stop");
  });
}
