#!/usr/bin/env node
// pyodidarian CLI entry point.
//
// Deliberately dependency-free and never compiled: it is the one path npm makes
// executable, so it has to work straight from the published tarball. All logic
// lives in the bundled build in ../lib, which `npm run compile` produces from
// build.ts + src/ (see the "prepare" script - the tarball always carries it).
import { main } from "../lib/pyodidarian.js";

main(process.argv.slice(2)).catch((err) => {
  console.error(err instanceof Error ? err.message : err);
  process.exit(1);
});
