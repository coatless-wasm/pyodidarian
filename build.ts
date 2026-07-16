import * as esbuild from "esbuild";
import * as fs from "fs";
import * as path from "path";

const isWatch = process.argv.includes("--watch");

const distDir = "dist";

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
