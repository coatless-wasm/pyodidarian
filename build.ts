import * as esbuild from "esbuild";
import * as fs from "fs";
import * as path from "path";

const isWatch = process.argv.includes("--watch");

const distDir = "dist";

// Dedupe singleton libraries. viewer-shell is consumed as SYMLINKED SOURCE, so without
// this esbuild resolves the shell's imports against viewer-shell/node_modules and bundles
// a SECOND copy of React and CodeMirror. CodeMirror's Extension identity is per module
// instance, so a duplicate copy throws "Unrecognized extension value in extension set";
// React hooks break the same way. Force every such package to this app's single copy.
function dedupeSingletons(): Record<string, string> {
  const nm = path.resolve("node_modules");
  const names = new Set<string>(["react", "react-dom"]);
  for (const scope of ["@codemirror", "@lezer"]) {
    const dir = path.join(nm, scope);
    if (fs.existsSync(dir)) for (const p of fs.readdirSync(dir)) names.add(`${scope}/${p}`);
  }
  const alias: Record<string, string> = {};
  for (const n of names) {
    const p = path.join(nm, n);
    if (fs.existsSync(p)) alias[n] = p;
  }
  return alias;
}

// Ensure dist directory exists
if (!fs.existsSync(distDir)) {
  fs.mkdirSync(distDir, { recursive: true });
}

// Copy index.html to dist
fs.copyFileSync("index.html", path.join(distDir, "index.html"));

const buildOptions: esbuild.BuildOptions = {
  entryPoints: ["src/index.tsx"],
  bundle: true,
  outfile: path.join(distDir, "app.js"),
  format: "esm",
  platform: "browser",
  target: ["es2021"],
  jsx: "automatic",
  minify: !isWatch,
  sourcemap: isWatch,
  loader: {
    ".css": "css",
  },
  define: {
    "process.env.NODE_ENV": isWatch ? '"development"' : '"production"',
  },
  alias: dedupeSingletons(),
  external: [],
};

async function build() {
  if (isWatch) {
    const ctx = await esbuild.context(buildOptions);
    await ctx.watch();
    console.log("Watching for changes...");
  } else {
    await esbuild.build(buildOptions);
    console.log("Build complete!");
  }
}

build().catch((err) => {
  console.error(err);
  process.exit(1);
});
