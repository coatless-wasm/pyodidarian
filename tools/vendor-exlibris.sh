#!/usr/bin/env bash
# Vendor the prebuilt exlibris-py bundle into the Python package.
#
# pyodidarian ships exlibris' compiled Pyodide viewer as bytes committed to this repo,
# under src/pyodidarian/_vendor/exlibris/, exactly as webrarian vendors exlibris-r into
# inst/viewer/. The two scripts share one interface (--ref, --from-dist, --allow-dirty,
# EXLIBRIS_DIR, VENDOR_EXLIBRIS_REF and a destination variable) and one PROVENANCE.json core
# (exlibrisCommit, exlibrisRef, exlibrisVersion, exlibrisDirty, vendoredAt, files, sources,
# plus one engine-client field: pyodideVersion here, webrClientVersion in webrarian).
#
# Copied from the exlibris build (dist/):  exlibris-py.js, exlibris-py.css, THIRD-PARTY-py.md,
#                                           LICENSE, EXCEPTION.md (the runtime exception)
# Copied from the exlibris source tree:     src/core/viewer-config.schema.json
# Written here:                             PROVENANCE.json (commit, ref, version, the Pyodide
#                                           version exlibris is built against, the sha256 of
#                                           each vendored file, and in "sources" of the dist/
#                                           notices they came from)
# Not touched:                              host.html (pyodidarian's own page template)
#
# Usage:
#   tools/vendor-exlibris.sh [--ref <git-ref>] [--from-dist] [--allow-dirty] [exlibris-checkout]
#
# Default mode (reproducible): `git archive <ref>` the checkout into a temp tree, build it
# there with `npm run build`, and copy the output; the checkout itself is only read.
#
# `--from-dist <checkout>` and `--ref <ref> <checkout>` mean the same here and in
# webrarian's script: the first copies the checkout's built dist/, the second builds that
# ref from scratch and vendors the result. Only the bare form differs: run bare this script
# builds DEFAULT_REF, whereas webrarian's copies the checkout's built dist/. So pass
# --from-dist or --ref explicitly in any command meant for both repositories.
#   --from-dist    copy the checkout's existing dist/ instead of building a ref; that is
#                  the build of the checked-out commit, so --ref is refused with it rather
#                  than ignored (both scripts refuse the pair; --ref always names the ref
#                  that is built)
#   --allow-dirty  only with --from-dist: copy from a dirty tree (recorded as
#                  "exlibrisDirty": true); without --from-dist nothing of the working tree
#                  reaches the output, so the flag is refused rather than ignored (both
#                  scripts refuse it with --ref; webrarian's accepts it bare, where its
#                  bare run copies dist/)
#
# Environment:
#   EXLIBRIS_DIR            the exlibris checkout when no argument is given (else ../exlibris)
#   VENDOR_EXLIBRIS_REF     the ref recorded in PROVENANCE.json, e.g. the branch a pinned
#                           commit is on while exlibris is unpushed; the commit recorded is
#                           always the one built
#   PYODIDARIAN_VENDOR_DIR  the destination (default src/pyodidarian/_vendor/exlibris; the
#                           test suite uses it)
#
# The Pyodide version exlibris-py is built and tested against (its npm `pyodide`
# dependency) is recorded as "pyodideVersion". It must be listed in
# src/pyodidarian/_data/pyodide-versions.json, the table bind() picks versions from, or the
# script stops: run the browser tests on that version and add its row first.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
VENDOR_DIR="${PYODIDARIAN_VENDOR_DIR:-$REPO_ROOT/src/pyodidarian/_vendor/exlibris}"

# The exlibris ref pyodidarian is pinned to. Bump it and re-run to take a new runtime;
# never hand-edit the vendored files or PROVENANCE.json.
DEFAULT_REF="a094625fb18af01220b9f6d065d43a7e1120a8dc"

usage() {
  echo "usage: tools/vendor-exlibris.sh [--ref <git-ref>] [--from-dist] [--allow-dirty] [exlibris-checkout]" >&2
}

REF="$DEFAULT_REF"
REF_GIVEN=0
FROM_DIST=0
ALLOW_DIRTY=0
EXLIBRIS_ARG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --ref)
      [[ $# -ge 2 ]] || { echo "error: --ref needs a value" >&2; exit 2; }
      REF="$2"; REF_GIVEN=1; shift 2 ;;
    --from-dist) FROM_DIST=1; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; [[ $# -gt 0 ]] && { EXLIBRIS_ARG="$1"; shift; } ;;
    -*) echo "error: unknown option: $1" >&2; usage; exit 2 ;;
    *) EXLIBRIS_ARG="$1"; shift ;;
  esac
done
if [[ "$ALLOW_DIRTY" -eq 1 && "$FROM_DIST" -eq 0 ]]; then
  echo "error: --allow-dirty applies only with --from-dist" >&2
  usage
  exit 2
fi
if [[ "$REF_GIVEN" -eq 1 && "$FROM_DIST" -eq 1 ]]; then
  echo "error: --ref and --from-dist cannot be combined" >&2
  usage
  exit 2
fi

if [[ -n "$EXLIBRIS_ARG" ]]; then
  CANDIDATES=("$EXLIBRIS_ARG")
elif [[ -n "${EXLIBRIS_DIR:-}" ]]; then
  CANDIDATES=("$EXLIBRIS_DIR")
else
  CANDIDATES=("$REPO_ROOT/../exlibris" "$REPO_ROOT/../../exlibris" "$HOME/Documents/GitHub/exlibris")
fi

EXLIBRIS=""
for candidate in "${CANDIDATES[@]}"; do
  resolved="$(cd "$candidate" 2>/dev/null && pwd || true)"
  if [[ -n "$resolved" && -f "$resolved/package.json" ]] \
     && git -C "$resolved" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    EXLIBRIS="$resolved"
    break
  fi
done
if [[ -z "$EXLIBRIS" ]]; then
  echo "error: no exlibris git checkout found in: ${CANDIDATES[*]}" >&2
  exit 1
fi

if command -v shasum >/dev/null 2>&1; then
  sha256_of() { shasum -a 256 "$1" | awk '{ print $1 }'; }
elif command -v sha256sum >/dev/null 2>&1; then
  sha256_of() { sha256sum "$1" | awk '{ print $1 }'; }
else
  echo "error: neither shasum nor sha256sum is available" >&2
  exit 1
fi

json_escape() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }
version_from() { awk -F'"' '/^[[:space:]]*"version"[[:space:]]*:/ { print $4; exit }' "$1" 2>/dev/null; }

WORK=""
cleanup() { if [[ -n "$WORK" && -d "$WORK" ]]; then rm -rf "$WORK"; fi; }
trap cleanup EXIT

if [[ "$FROM_DIST" -eq 1 ]]; then
  COMMIT="$(git -C "$EXLIBRIS" rev-parse HEAD)"
  REF="$(git -C "$EXLIBRIS" describe --tags --exact-match HEAD 2>/dev/null \
         || git -C "$EXLIBRIS" symbolic-ref --short -q HEAD \
         || echo "${COMMIT:0:7}")"
  DIRTY="false"
  if [[ -n "$(git -C "$EXLIBRIS" status --porcelain)" ]]; then
    if [[ "$ALLOW_DIRTY" -eq 0 ]]; then
      echo "error: $EXLIBRIS has uncommitted changes; commit them or pass --allow-dirty" >&2
      exit 1
    fi
    echo "warning: vendoring from a dirty exlibris checkout (--allow-dirty)" >&2
    DIRTY="true"
  fi
  SRC="$EXLIBRIS"
else
  if ! COMMIT="$(git -C "$EXLIBRIS" rev-parse "${REF}^{commit}" 2>/dev/null)"; then
    echo "error: ref '$REF' not found in $EXLIBRIS" >&2
    exit 1
  fi
  DIRTY="false"
  WORK="$(mktemp -d)"
  echo "Exporting exlibris $REF (${COMMIT:0:7}) to a temp tree..."
  git -C "$EXLIBRIS" archive "$COMMIT" | tar -x -C "$WORK"
  if [[ -d "$EXLIBRIS/node_modules" ]] && cmp -s "$EXLIBRIS/package-lock.json" "$WORK/package-lock.json"; then
    ln -s "$EXLIBRIS/node_modules" "$WORK/node_modules"
  else
    (cd "$WORK" && npm ci)
  fi
  echo "Building exlibris $REF..."
  (cd "$WORK" && npm run build)
  SRC="$WORK"
fi
# The ref recorded in PROVENANCE.json. Vendoring at a pinned commit would record that
# commit; the caller may name the ref it pinned instead (the branch, while exlibris is
# unpushed), as with webrarian's script. The commit itself is always the one built.
if [[ -n "${VENDOR_EXLIBRIS_REF:-}" ]]; then
  REF="$VENDOR_EXLIBRIS_REF"
fi
VERSION="$(version_from "$SRC/package.json")"
[[ -n "$VERSION" ]] || VERSION="unknown"

# The installed npm package wins (it is what the build used); else the exact pin in
# package.json.
if [[ -f "$SRC/node_modules/pyodide/package.json" ]]; then
  PYODIDE_VERSION="$(version_from "$SRC/node_modules/pyodide/package.json")"
else
  PYODIDE_VERSION="$(awk -F'"' '/^[[:space:]]*"pyodide"[[:space:]]*:/ { print $4; exit }' "$SRC/package.json")"
fi
if [[ ! "$PYODIDE_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "error: could not read an exact pyodide version from exlibris (got '${PYODIDE_VERSION}'); run 'npm ci' in $EXLIBRIS" >&2
  exit 1
fi
VERSIONS_TABLE="$REPO_ROOT/src/pyodidarian/_data/pyodide-versions.json"
if ! grep -Eq "\"version\"[[:space:]]*:[[:space:]]*\"${PYODIDE_VERSION//./\\.}\"" "$VERSIONS_TABLE"; then
  echo "error: exlibris is built against Pyodide $PYODIDE_VERSION, which $VERSIONS_TABLE does not list; run the browser tests on it and add its row first" >&2
  exit 1
fi

# name in the vendor dir <- path in the exlibris tree
FILES=(
  "exlibris-py.js:dist/exlibris-py.js"
  "exlibris-py.css:dist/exlibris-py.css"
  "THIRD-PARTY-py.md:dist/THIRD-PARTY-py.md"
  "viewer-config.schema.json:src/core/viewer-config.schema.json"
  "LICENSE:dist/LICENSE"
  "EXCEPTION.md:dist/EXCEPTION.md"
)
# The dist/ notices recorded under "sources", keyed as exlibris names them (webrarian's
# PROVENANCE.json records its THIRD-PARTY-r.md and EXCEPTION.md the same way).
SOURCES=("THIRD-PARTY-py.md" "EXCEPTION.md")
for pair in "${FILES[@]}"; do
  [[ -f "$SRC/${pair#*:}" ]] || { echo "error: $SRC/${pair#*:} not found (is this an exlibris >= P1 tree, and was it built?)" >&2; exit 1; }
done

mkdir -p "$VENDOR_DIR"
entries=""
for pair in "${FILES[@]}"; do
  name="${pair%%:*}"
  cp "$SRC/${pair#*:}" "$VENDOR_DIR/$name"
  entries+="    \"$name\": \"$(sha256_of "$VENDOR_DIR/$name")\","$'\n'
done
entries="${entries%,$'\n'}"
sources=""
for name in "${SOURCES[@]}"; do
  sources+="    \"$name\": \"$(sha256_of "$SRC/dist/$name")\","$'\n'
done
sources="${sources%,$'\n'}"

cat > "$VENDOR_DIR/PROVENANCE.json" <<JSON
{
  "exlibrisCommit": "$(json_escape "$COMMIT")",
  "exlibrisRef": "$(json_escape "$REF")",
  "exlibrisVersion": "$(json_escape "$VERSION")",
  "exlibrisDirty": $DIRTY,
  "pyodideVersion": "$(json_escape "$PYODIDE_VERSION")",
  "vendoredAt": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "files": {
$entries
  },
  "sources": {
$sources
  }
}
JSON

echo "Vendored exlibris ${COMMIT:0:7} ($REF, v$VERSION, Pyodide $PYODIDE_VERSION, dirty=$DIRTY) into $VENDOR_DIR"
