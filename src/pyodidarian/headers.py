"""Caching and isolation for visitors: the ``_headers`` file, the netlify.toml
``circulate_via_netlify`` writes, and the optional service worker or its kill switch.

``_headers`` is the only file pyodidarian puts COOP/COEP and cache rules in: Netlify reads it
on a CLI deploy and on a drag-and-drop of the site folder alike, and Cloudflare Pages reads it
too. The generated ``netlify.toml`` holds ``[build] publish`` only.

Only bytes that can never change under the same URL are cached as immutable: the Pyodide
runtime and wheels under ``pyodide/<version>/`` (the version is in the path), built wheels
under ``wheels/<sha8>/`` and the content-hashed viewer files. Everything a build rewrites at
a stable URL (the page, ``vfs-files/``, the site's own ``pyodide-lock.json``, ``LICENSES/``,
``sw.js``) is ``no-cache``: the browser keeps a copy but asks whether it changed, so a
redeploy is picked up on the next visit (M36).

No two rules set the same header on overlapping paths. Netlify and Cloudflare Pages join the
values of a header that several matching rules set, so an overlap would produce
``Cache-Control: immutable, no-cache``; that is why the runtime directory is covered by
extension (``*.whl``, ``*.wasm``, ...) and its ``pyodide-lock.json`` by its own rule. Netlify
also joins ``_headers`` with ``netlify.toml``, so for a hand-written netlify.toml a path it
already gives a ``Cache-Control`` is left out of ``_headers`` (:func:`netlify_cache_paths`),
and so is COOP or COEP when it sets that header itself (:func:`netlify_sets_isolation`).

Rule paths follow both hosts' matching: a ``*`` matches any characters, ``/`` included, and
may stand anywhere in a path segment (Netlify: "Wildcards (*) can be used at any place inside
of a path segment"; Cloudflare Pages: "a splat pattern ... will greedily match all characters.
You may only include a single splat in the URL"). Every rule has at most one ``*`` and no
``:``, which Cloudflare would read as a placeholder.

The vendored ``plotly.<sha8>.min.js`` also carries ``Cross-Origin-Resource-Policy:
cross-origin``: exlibris draws a figure inside a sandboxed ``srcdoc`` frame, whose origin is
opaque, so under the page's COEP ``require-corp`` the browser blocks any script that does not
say it may be embedded from another origin (Chromium: ``ERR_BLOCKED_BY_RESPONSE``).
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import tomli_w

from pyodidarian import _ui

IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"
ALLOW_ANY_ORIGIN = ("Access-Control-Allow-Origin", "*")
HEADERS_FILE = "_headers"
SW_FILE = "sw.js"
ENGINE_EXTENSIONS = ("whl", "tar", "zip", "wasm", "mjs", "js", "map")
ISOLATION = (
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Embedder-Policy", "require-corp"),
)
ISOLATION_NAMES = frozenset(name for name, _ in ISOLATION)
EMBEDDABLE = ("Cross-Origin-Resource-Policy", "cross-origin")
_TEMPLATES = resources.files("pyodidarian") / "_templates" / "site"
_IMMUTABLE_PATH = re.compile(
    r"^(?:pyodide/[^/]+/(?!pyodide-lock\.json$)[^/]+"
    r"|wheels/.+"
    r"|exlibris-py\.[0-9a-f]{8}\.(?:js|css)"
    r"|plotly\.[0-9a-f]{8}\.min\.js)$"
)
_FIGURE_SCRIPT = re.compile(r"^plotly\.[0-9a-f]{8}\.min\.js$")
_BUILD_ID = re.compile(r"^[0-9a-f]{16}$")


@dataclass(frozen=True)
class HeaderRule:
    path: str
    headers: tuple[tuple[str, str], ...]


def _rule(path: str, value: str) -> HeaderRule:
    return HeaderRule(path, (("Cache-Control", value),))


def is_figure_script(rel: str) -> bool:
    """Whether a site-relative path is the vendored plotly.js, which exlibris loads inside a
    sandboxed figure frame (an opaque origin), so it must be served as embeddable."""
    return bool(_FIGURE_SCRIPT.match(rel))


def cache_rules(
    *,
    engine_dir: str | None,
    hashed: Iterable[str] = (),
    no_cache: Iterable[str] = (),
    cors: Iterable[str] = (),
) -> list[HeaderRule]:
    """The cache rules for a site.

    ``engine_dir`` is ``pyodide/<version>`` when the site serves the runtime itself (offline
    sites and mirrors), else None. ``hashed`` are content-hashed files at the site root.
    ``no_cache`` adds per-build paths such as a mirror's ``/simple/*`` pages. ``cors`` names
    rules that pages on other origins may read (``Access-Control-Allow-Origin: *``): a
    mirror's index and wheels, which other sites install from, as webrarian's ``/repo/*``.
    """
    rules = [
        _rule(path, REVALIDATE)
        for path in ("/", "/index.html", f"/{SW_FILE}", "/vfs-files/*", "/LICENSES/*", *no_cache)
    ]
    if engine_dir:
        rules.append(_rule(f"/{engine_dir}/pyodide-lock.json", REVALIDATE))
        rules += [_rule(f"/{engine_dir}/*.{ext}", IMMUTABLE) for ext in ENGINE_EXTENSIONS]
    rules.append(_rule("/wheels/*", IMMUTABLE))
    for name in sorted(hashed):
        extra = (EMBEDDABLE,) if is_figure_script(name) else ()
        rules.append(HeaderRule(f"/{name}", (("Cache-Control", IMMUTABLE), *extra)))
    open_paths = set(cors)
    missing = open_paths - {r.path for r in rules}
    if missing:
        raise ValueError(f"no cache rule to open to other origins: {', '.join(sorted(missing))}")
    return [
        HeaderRule(r.path, (*r.headers, ALLOW_ANY_ORIGIN)) if r.path in open_paths else r
        for r in rules
    ]


def is_immutable(rel: str) -> bool:
    """Whether a site-relative path is in the immutable set (``_headers`` and ``sw.js`` agree)."""
    return bool(_IMMUTABLE_PATH.match(rel))


_PREAMBLE = """\
# Generated by pyodidarian on every build; do not edit.
#
# Netlify and Cloudflare Pages read this file from the published directory; it is the only
# place pyodidarian sets cross-origin isolation (COOP/COEP) and caching. GitHub Pages
# cannot set response headers and ignores it. There, `build.service-worker: true` in
# _pyodidarian.yml caches this site's own immutable files: the hashed viewer files, wheels/
# and, for an offline build (`build.offline: true`), the Pyodide runtime. An online site
# loads the runtime from jsDelivr, which the worker leaves to the browser's HTTP cache.
#
# Immutable: only paths whose bytes never change under the same URL. no-cache: everything a
# build rewrites at a stable URL, so a redeploy is picked up on the next visit.
"""


def render_headers(rules: Sequence[HeaderRule], *, isolation: Collection[str]) -> str:
    """The ``_headers`` file. ``isolation`` names the COOP/COEP headers to set on ``/*``
    (normally :data:`ISOLATION_NAMES`); leave one out only when a hand-written netlify.toml
    sets it, since Netlify reads both and a doubled value is invalid."""
    blocks: list[str] = []
    wanted = [(k, v) for k, v in ISOLATION if k in isolation]
    if wanted:
        blocks.append("\n".join(["/*", *(f"  {k}: {v}" for k, v in wanted)]))
    for rule in rules:
        blocks.append("\n".join([rule.path, *(f"  {k}: {v}" for k, v in rule.headers)]))
    return _PREAMBLE + "\n" + "\n\n".join(blocks) + "\n"


def write_headers(site: Path, rules: Sequence[HeaderRule], *, isolation: Collection[str]) -> Path:
    path = Path(site) / HEADERS_FILE
    path.write_text(render_headers(rules, isolation=isolation), encoding="utf-8")
    return path


def render_netlify_toml(*, publish: str) -> str:
    """The netlify.toml ``circulate_via_netlify`` writes: the publish directory only.

    COOP/COEP and the cache rules live in the site's ``_headers``, which Netlify also reads on
    a drag-and-drop of the folder; stating them here too would join each value with itself."""
    comment = (
        "# Generated by pyodidarian (circulate_via_netlify). Netlify serves the site pyodidarian\n"
        "# already built; nothing is built on Netlify. The site's own _headers file sets the\n"
        "# cross-origin isolation and caching headers. Re-run with overwrite=True to refresh.\n\n"
    )
    return comment + tomli_w.dumps({"build": {"publish": publish}})


def _netlify_header_entries(path: Path, *, warn: bool) -> list[dict]:
    """The ``[[headers]]`` tables of a netlify.toml; none when it cannot be read."""
    try:
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as err:
        if warn:
            _ui.warning(f"Could not read {Path(path).name} ({err}); _headers keeps every rule")
        return []
    entries = data.get("headers")
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def netlify_cache_paths(path: Path) -> frozenset[str]:
    """The paths a hand-written ``netlify.toml`` already gives a ``Cache-Control`` header.

    Netlify joins the values of a header set for the same path in ``_headers`` and in
    ``netlify.toml``, so ``/wheels/*`` in both would be sent ``immutable, …, immutable``; a
    build leaves these paths out of ``_headers``. Only the exact path is matched. A file that
    cannot be read counts as setting none, with a warning.
    """
    found: set[str] = set()
    for entry in _netlify_header_entries(path, warn=True):
        values = entry.get("values")
        if isinstance(values, dict) and any(str(k).lower() == "cache-control" for k in values):
            found.add(str(entry.get("for")))
    return frozenset(found)


def netlify_sets_isolation(path: Path) -> frozenset[str]:
    """Which of COOP and COEP a hand-written ``netlify.toml`` sets itself (spelled as in
    :data:`ISOLATION`).

    ``_headers`` leaves each of those to it: Netlify would join the two values into
    ``same-origin, same-origin`` (or ``require-corp, require-corp``), which is not valid, and the
    page would silently lose cross-origin isolation. The one it does not set stays in
    ``_headers``. Detected by content, as webrarian does; the netlify.toml
    ``circulate_via_netlify`` writes sets neither. A file that cannot be read counts as
    setting none (``netlify_cache_paths`` has already warned).
    """
    by_lower: dict[str, str] = {name.lower(): name for name in ISOLATION_NAMES}
    found: set[str] = set()
    for entry in _netlify_header_entries(path, warn=False):
        values = entry.get("values")
        if isinstance(values, dict):
            found.update(by_lower[k] for k in (str(k).lower() for k in values) if k in by_lower)
    return frozenset(found)


# --------------------------------------------------------------------------- service worker
def build_id(site: Path) -> str:
    """16 hex digits over the immutable files (path, size and sha256 of each): unchanged
    runtime and wheels keep a returning visitor's cache; any change rotates it."""
    site = Path(site)
    digest = hashlib.sha256()
    for path in sorted(p for p in site.rglob("*") if p.is_file()):
        rel = path.relative_to(site).as_posix()
        if not is_immutable(rel):
            continue
        file_digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                file_digest.update(chunk)
        digest.update(f"{rel}\0{path.stat().st_size}\0{file_digest.hexdigest()}\n".encode())
    return digest.hexdigest()[:16]


def render_service_worker(site_build_id: str) -> str:
    if not _BUILD_ID.match(site_build_id):
        raise ValueError(f"service worker: invalid build id {site_build_id!r}")
    text = (_TEMPLATES / "sw.js").read_text(encoding="utf-8")
    return text.replace("{{build_id}}", site_build_id)


def kill_switch() -> str:
    """A worker that deletes its caches, unregisters itself and reloads its pages.

    Every build with ``build.service-worker`` off writes it as ``sw.js``: a build cannot see
    whether an earlier deploy registered a worker (CI builds from scratch), and a browser only
    fetches ``sw.js`` to update a worker it already has, so the file costs nothing otherwise."""
    return (_TEMPLATES / "sw-kill-switch.js").read_text(encoding="utf-8")


REGISTRATION = (
    '<script>if ("serviceWorker" in navigator) { navigator.serviceWorker.register("sw.js")'
    '.catch(function (err) { console.warn("pyodidarian: service worker registration failed",'
    " err); }); }</script>"
)
