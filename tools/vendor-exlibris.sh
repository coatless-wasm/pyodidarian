#!/usr/bin/env bash
# Vendor the prebuilt exlibris-py bundle into vendor/.
#
# pyodidarian ships exlibris' compiled Pyodide viewer (exlibris-py.js/.css) as
# bytes committed to THIS repo, exactly as the sibling R package `webrarian`
# vendors exlibris-r into inst/viewer/. Vendoring - rather than depending on
# `file:../exlibris` - is what makes pyodidarian installable by anyone: exlibris
# is a private repo whose package `main`/`types` point at raw `src/*.ts` with
# `dist/` gitignored, so an npm dependency on it would hand consumers no
# runtime bundle at all.
#
# Every vendored file is recorded, with its sha256 and the exlibris commit/ref
# that produced it, in vendor/PROVENANCE.json, so a stale or hand-edited
# bundle is detectable.
#
# Usage:
#   tools/vendor-exlibris.sh [--ref <git-ref>] [--from-dist [--allow-dirty]] \
#                            [path-to-exlibris-checkout]
#
# Default mode (reproducible): `git archive <ref>` the exlibris checkout into a
# temp tree, build it there, and copy the output. The exlibris checkout is only
# ever READ - its working tree, branch and dist/ are left untouched, so the
# recorded ref always describes the copied bytes even when the checkout sits on
# some unrelated branch.
#
# --from-dist: copy the checkout's existing dist/ instead of building. Faster,
# but only reproducible from a clean tree, so a dirty tree is refused unless
# --allow-dirty is also passed (recorded as "exlibrisDirty": true).
#
# The checkout defaults to ../exlibris relative to this repo's root; override
# with an explicit argument or the EXLIBRIS_DIR environment variable.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
VENDOR_DIR="$REPO_ROOT/vendor"

# The exlibris ref pyodidarian is pinned to. Bump this (and re-run) to take a new
# runtime; do not hand-edit vendor/ or vendor/PROVENANCE.json.
DEFAULT_REF="vendored-2026-08-02"

usage() {
  echo "usage: tools/vendor-exlibris.sh [--ref <git-ref>] [--from-dist [--allow-dirty]] [path-to-exlibris-checkout]" >&2
}

REF="$DEFAULT_REF"
FROM_DIST=0
ALLOW_DIRTY=0
EXLIBRIS_ARG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --ref)
      [[ $# -ge 2 ]] || { echo "error: --ref needs a value" >&2; exit 2; }
      REF="$2"; shift 2 ;;
    --from-dist) FROM_DIST=1; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; [[ $# -gt 0 ]] && { EXLIBRIS_ARG="$1"; shift; } ;;
    -*) echo "error: unknown option: $1" >&2; usage; exit 2 ;;
    *) EXLIBRIS_ARG="$1"; shift ;;
  esac
done

# --- locate the exlibris checkout ------------------------------------------

if [[ -n "$EXLIBRIS_ARG" ]]; then
  CANDIDATES=("$EXLIBRIS_ARG")
elif [[ -n "${EXLIBRIS_DIR:-}" ]]; then
  CANDIDATES=("$EXLIBRIS_DIR")
else
  CANDIDATES=(
    "$REPO_ROOT/../exlibris"
    "$REPO_ROOT/../../exlibris"
    "$HOME/Documents/GitHub/exlibris"
  )
fi

EXLIBRIS_DIR=""
for candidate in "${CANDIDATES[@]}"; do
  resolved="$(cd "$candidate" 2>/dev/null && pwd || true)"
  if [[ -n "$resolved" && -f "$resolved/build.ts" ]] \
     && git -C "$resolved" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    EXLIBRIS_DIR="$resolved"
    break
  fi
done

if [[ -z "$EXLIBRIS_DIR" ]]; then
  echo "error: no exlibris git checkout found in any of:" >&2
  for candidate in "${CANDIDATES[@]}"; do echo "  $candidate" >&2; done
  echo "  Pass its path explicitly: tools/vendor-exlibris.sh /path/to/exlibris" >&2
  exit 1
fi

# sha256 helper: macOS ships shasum, most Linux images ship sha256sum.
if command -v shasum >/dev/null 2>&1; then
  sha256_of() { shasum -a 256 "$1" | awk '{ print $1 }'; }
elif command -v sha256sum >/dev/null 2>&1; then
  sha256_of() { sha256sum "$1" | awk '{ print $1 }'; }
else
  echo "error: neither shasum nor sha256sum is available; cannot record provenance" >&2
  exit 1
fi

json_escape() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }

version_from() {
  awk -F'"' '/^[[:space:]]*"version"[[:space:]]*:/ { print $4; exit }' "$1" 2>/dev/null
}

# --- produce a dist/ to copy from ------------------------------------------

WORK=""
cleanup() { [[ -n "$WORK" && -d "$WORK" ]] && rm -rf "$WORK"; }
trap cleanup EXIT

if [[ "$FROM_DIST" -eq 1 ]]; then
  # Copy whatever the checkout has already built.
  EXLIBRIS_COMMIT="$(git -C "$EXLIBRIS_DIR" rev-parse HEAD)"
  REF="$(git -C "$EXLIBRIS_DIR" describe --tags --exact-match HEAD 2>/dev/null || echo "$EXLIBRIS_COMMIT")"
  EXLIBRIS_DIRTY="false"
  if [[ -n "$(git -C "$EXLIBRIS_DIR" status --porcelain)" ]]; then
    if [[ "$ALLOW_DIRTY" -eq 0 ]]; then
      echo "error: exlibris checkout has a dirty working tree: $EXLIBRIS_DIR" >&2
      git -C "$EXLIBRIS_DIR" status --porcelain >&2
      echo "  The recorded commit ($EXLIBRIS_COMMIT) would not describe the copied" >&2
      echo "  bytes. Commit/stash the changes, or re-run with --allow-dirty." >&2
      exit 1
    fi
    echo "warning: vendoring from a DIRTY exlibris checkout (--allow-dirty)" >&2
    EXLIBRIS_DIRTY="true"
  fi
  SRC_DIST="$EXLIBRIS_DIR/dist"
  EXLIBRIS_VERSION="$(version_from "$EXLIBRIS_DIR/package.json")"
  if [[ ! -f "$SRC_DIST/exlibris-py.js" ]]; then
    echo "error: $SRC_DIST/exlibris-py.js not found - run 'npm run build' in $EXLIBRIS_DIR first." >&2
    exit 1
  fi
else
  # Reproducible path: export <ref> to a temp tree and build THAT, so the
  # checkout's branch/worktree/dist are irrelevant and left alone.
  if ! EXLIBRIS_COMMIT="$(git -C "$EXLIBRIS_DIR" rev-parse "${REF}^{commit}" 2>/dev/null)"; then
    echo "error: ref '$REF' not found in $EXLIBRIS_DIR" >&2
    exit 1
  fi
  EXLIBRIS_DIRTY="false"
  WORK="$(mktemp -d)"
  echo "Exporting exlibris $REF (${EXLIBRIS_COMMIT:0:7}) to a temp tree..."
  git -C "$EXLIBRIS_DIR" archive "$EXLIBRIS_COMMIT" | tar -x -C "$WORK"
  EXLIBRIS_VERSION="$(version_from "$WORK/package.json")"

  # Reuse the checkout's node_modules when its lockfile is byte-identical to the
  # ref's (the common case, and it saves a multi-minute install). Otherwise the
  # installed tree may not be the one the ref pins, so install from the ref's own
  # lockfile instead.
  if [[ -d "$EXLIBRIS_DIR/node_modules" ]] \
     && cmp -s "$EXLIBRIS_DIR/package-lock.json" "$WORK/package-lock.json"; then
    echo "Reusing $EXLIBRIS_DIR/node_modules (lockfile matches $REF)."
    ln -s "$EXLIBRIS_DIR/node_modules" "$WORK/node_modules"
  else
    echo "Installing exlibris dependencies from the $REF lockfile (npm ci)..."
    (cd "$WORK" && npm ci)
  fi

  echo "Building exlibris $REF..."
  (cd "$WORK" && ./node_modules/.bin/tsx build.ts)
  SRC_DIST="$WORK/dist"
fi

[[ -n "$EXLIBRIS_VERSION" ]] || EXLIBRIS_VERSION="unknown"

# --- copy ------------------------------------------------------------------

mkdir -p "$VENDOR_DIR"
for f in exlibris-py.js exlibris-py.css; do
  [[ -f "$SRC_DIST/$f" ]] || { echo "error: $SRC_DIST/$f not found" >&2; exit 1; }
  cp "$SRC_DIST/$f" "$VENDOR_DIR/$f"
done

# --- provenance record -----------------------------------------------------

# Hashes are of the freshly written destination files, i.e. of exactly the bytes
# this package ships. Keys under "files" are relative to vendor/ (where this
# JSON lives).
js_sha="$(sha256_of "$VENDOR_DIR/exlibris-py.js")"
css_sha="$(sha256_of "$VENDOR_DIR/exlibris-py.css")"
vendored_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

cat > "$VENDOR_DIR/PROVENANCE.json" <<JSON
{
  "exlibrisCommit": "$(json_escape "$EXLIBRIS_COMMIT")",
  "exlibrisRef": "$(json_escape "$REF")",
  "exlibrisVersion": "$(json_escape "$EXLIBRIS_VERSION")",
  "exlibrisDirty": $EXLIBRIS_DIRTY,
  "vendoredAt": "$vendored_at",
  "files": {
    "exlibris-py.js": "$js_sha",
    "exlibris-py.css": "$css_sha"
  }
}
JSON

js_size=$(du -h "$VENDOR_DIR/exlibris-py.js" | cut -f1 | tr -d ' ')
css_size=$(du -h "$VENDOR_DIR/exlibris-py.css" | cut -f1 | tr -d ' ')

echo "Vendored exlibris-py from $SRC_DIST into $VENDOR_DIR"
echo "  exlibris-py.js  ($js_size)"
echo "  exlibris-py.css ($css_size)"
echo "  PROVENANCE.json (exlibris ${EXLIBRIS_COMMIT:0:7}, ref $REF, v$EXLIBRIS_VERSION, dirty=$EXLIBRIS_DIRTY)"
echo
echo "NOTE: vendor/exlibris.d.ts is hand-maintained - it mirrors exlibris'"
echo "      src/core/viewer-config.schema.json. Re-check it whenever this pin moves."
