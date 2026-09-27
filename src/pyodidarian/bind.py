"""``bind()``: build a collection into a static site.

The pipeline, in order (the design spec's twelve steps):

1. Load and validate ``_pyodidarian.yml``; check that ``auto-open``, ``auto-run`` and
   ``startup-script`` name included files; pick the Pyodide version.
2. Guard the output directory (see :mod:`pyodidarian._output`).
3. Build into ``<output>.tmp-<pid>`` and swap it in only on success.
4. Resolve through ``pylock.pyodidarian.toml``; copy local and GitHub wheels to
   ``wheels/<sha8>/``.
5. Engine: the CDN online; offline, the runtime and every wheel under ``pyodide/<version>/``
   with a site ``pyodide-lock.json`` (and plotly.js when plotly is installed).
6. Files: copied to ``vfs-files/``, notebooks converted to ``.py``.
7. The viewer config, injected into the page.
8. The exlibris-py bundle under content-hashed names.
9. Branding, custom CSS and meta tags.
10. ``LICENSES/``.
11. ``_headers`` and the optional service worker (or a kill switch that retires one).
12. The build marker, the swap, and a size breakdown.
"""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from pyodidarian import packages, viewer
from pyodidarian.config import Config
from pyodidarian.engine import CORE_FILES, OPTIONAL_FILES
from pyodidarian.errors import ConfigError
from pyodidarian.files import FileSelection, notebook_to_py
from pyodidarian.resolver.pyodide_lock import PyodideLock
from pyodidarian.resolver.resolve import Closure, ClosureEntry

PARTS = ("engine", "packages", "files", "viewer")


# --------------------------------------------------------------------------- step 1: roles
@dataclass(frozen=True)
class Roles:
    """Site-relative names of the files the page opens, runs and runs first."""

    auto_open: tuple[str, ...]
    auto_run: tuple[str, ...]
    startup_script: str | None


def _clean_entry(entry: str) -> str:
    text = PurePosixPath(entry.replace("\\", "/")).as_posix()
    while text.startswith("./"):
        text = text[2:]
    return text


def _listing(names: Sequence[str], limit: int = 10) -> str:
    """``a, b, c``: the first ``limit`` names and a count of the rest, or ``none``."""
    shown = ", ".join(names[:limit]) or "none"
    more = f" (and {len(names) - limit} more)" if len(names) > limit else ""
    return shown + more


def resolve_roles(config: Config, selection: FileSelection) -> Roles:
    """Map ``repl.auto-open``, ``auto-run`` and ``startup-script`` onto included files.

    An entry is a path relative to the collection; a notebook may be named by its ``.ipynb``
    path or its ``.py`` name. A bare file name (``setup.py``) names the one included file
    whose last path segment it is, a notebook's ``.ipynb`` name included, as in webrarian.
    Every entry that names no included file, or several, is reported in one error. With
    ``auto-open`` unset, the site opens the first included ``.py`` file that is not the
    startup script.
    """
    names = {f.name for f in selection.files}
    by_source = {
        f.source.relative_to(config.root).as_posix(): f.name for f in selection.files if f.notebook
    }
    by_segment: dict[str, set[str]] = {}
    for f in selection.files:
        by_segment.setdefault(PurePosixPath(f.name).name, set()).add(f.name)
        if f.notebook:
            by_segment.setdefault(f.source.name, set()).add(f.name)
    problems: list[str] = []
    unmatched = False

    def lookup(entry: str, key: str) -> str | None:
        nonlocal unmatched
        clean = _clean_entry(entry)
        found = clean if clean in names else by_source.get(clean)
        if found is not None:
            return found
        # A path with a "/" is never a last segment, so only a bare name gets here with hits.
        hits = sorted(by_segment.get(clean, ()))
        if len(hits) == 1:
            return hits[0]
        if hits:
            problems.append(
                f"`repl.{key}` names {entry}, which matches {len(hits)} included files: "
                f"{_listing(hits)}; write the path relative to the collection"
            )
        else:
            unmatched = True
            problems.append(f"`repl.{key}` names {entry}, which is not one of the included files")
        return None

    startup = None
    if config.repl.startup_script is not None:
        startup = lookup(config.repl.startup_script, "startup-script")
    run = [lookup(e, "auto-run") for e in config.repl.auto_run]
    if config.repl.auto_open is None:
        opened = [n for n in sorted(names) if n.endswith(".py") and n != startup][:1]
    else:
        opened = [lookup(e, "auto-open") for e in config.repl.auto_open]
    if problems:
        if unmatched:
            problems.append(
                f"the included files are: {_listing(sorted(names))}; check files.include"
            )
        raise ConfigError(problems)
    return Roles(tuple(n for n in opened if n), tuple(n for n in run if n), startup)


# --------------------------------------------------------------------------- step 4: packages
def dependency_order(closure: Closure) -> list[ClosureEntry]:
    """Closure entries with every dependency before its dependents (ties by name)."""
    by_name = {e.name: e for e in closure}
    seen: set[str] = set()
    out: list[ClosureEntry] = []

    def visit(entry: ClosureEntry) -> None:
        if entry.name in seen:
            return
        seen.add(entry.name)
        for dep in sorted(entry.depends):
            if dep in by_name:
                visit(by_name[dep])
        out.append(entry)

    for entry in sorted(closure, key=lambda e: e.name):
        visit(entry)
    return out


def requested_names(config: Config, closure: Closure) -> frozenset[str]:
    """What the collection asks for, as closure names: its requirements (the list and the
    requirements file) and its local and GitHub packages."""
    present = {e.name for e in closure}
    asked = {
        str(canonicalize_name(Requirement(r).name))
        for r in packages.requirement_inputs(config, warn=False)
    }
    asked |= {e.name for e in closure if e.source in ("local", "github")}
    return frozenset(asked & present)


def distribution_depends(closure: Closure, lock: PyodideLock) -> dict[str, tuple[str, ...]]:
    """Each distribution package's ``depends`` in the Pyodide lock (canonical names): the
    edges ``loadPackage`` follows on the CDN. A closure entry's own ``depends`` can hold more
    (the dependencies of an extra), which ``loadPackage`` never sees online."""
    out: dict[str, tuple[str, ...]] = {}
    for e in closure:
        found = lock.get(e.name) if e.source == "distribution" else None
        if found is not None:
            out[e.name] = found.depends
    return out


def _distribution_roots(
    order: Sequence[ClosureEntry], edges: Mapping[str, Collection[str]], asked: Collection[str]
) -> list[str]:
    """The distribution packages to name so that ``loadPackage``, following ``edges``, loads
    every one: those asked for, those no other one depends on, then any still unreached (a
    cycle nothing asked for). In dependency order."""
    names = [e.name for e in order if e.source == "distribution"]
    depended = {d for n in names for d in edges.get(n, ()) if d != n}
    listed: set[str] = set()
    covered: set[str] = set()

    def take(name: str) -> None:
        listed.add(name)
        stack = [name]
        while stack:
            current = stack.pop()
            if current not in covered:
                covered.add(current)
                stack.extend(edges.get(current, ()))

    for name in names:
        if name in asked or name not in depended:
            take(name)
    for name in names:
        if name not in covered:
            take(name)
    return [n for n in names if n in listed]


def install_list(
    closure: Closure,
    *,
    offline: bool,
    wheel_urls: Mapping[str, str],
    pypi: str,
    roots: Collection[str] | None = None,
    lock_depends: Mapping[str, Collection[str]] | None = None,
) -> list[str]:
    """``packages.install`` for the viewer config.

    Offline, every wheel is in the site's own lock, so only the roots are listed, by name, and
    ``loadPackage`` follows the lock's ``depends`` without leaving the site. Online:
    distribution packages by name (``loadPackage`` from the CDN), PyPI packages pinned to their
    locked version and dependencies first (so micropip finds them already installed), packages
    from other indexes by their locked wheel URL (the file the lock names, whatever indexes
    the page's micropip searches), and local and GitHub wheels by their page-relative
    ``wheels/<sha8>/<file>`` URL.

    ``roots`` are the names the collection asked for (:func:`requested_names`). Without them,
    a root is an entry nothing else depends on, which misses every package in a dependency
    cycle (``a -> b -> a``); ``bind`` always passes them.

    ``lock_depends`` (:func:`distribution_depends`) are the edges the CDN's lock gives
    ``loadPackage``. Online, a distribution package is named unless one already named reaches
    it through them, so a package only an extra pulls in (``idna`` for
    ``jsonschema[format-nongpl]``) is named too. Without them the closure's own edges are
    used; ``bind`` always passes them.
    """
    order = dependency_order(closure)
    if offline:
        if roots is not None:
            return [e.name for e in order if e.name in roots]
        depended = {d for e in closure for d in e.depends}
        return [e.name for e in order if e.name not in depended]
    edges = lock_depends if lock_depends is not None else {e.name: e.depends for e in closure}
    out = _distribution_roots(order, edges, set(roots or ()))
    for e in order:
        if e.source == "pypi":
            from_pypi = (e.index_url or pypi) == pypi
            out.append(e.pin if from_pypi or e.url is None else e.url)
        elif e.source in ("local", "github"):
            out.append(wheel_urls[e.name])
    return out


def browser_index_warning(closure: Closure, *, pypi: str) -> str | None:
    """The warning an online build prints when visitors' browsers fetch wheels from an index
    other than PyPI, or None.

    The page is cross-origin isolated (COEP ``require-corp``), so such an index must be public
    and answer with CORS headers; a private or internal index works at bind time and then
    fails for every visitor. An offline build serves the wheels itself.
    """
    found = sorted(
        (e.name, e.index_url)
        for e in closure
        if e.source == "pypi" and e.index_url and e.index_url != pypi
    )
    if not found:
        return None
    listed = ", ".join(f"{name} ({index})" for name, index in found)
    return (
        f"Visitors' browsers will download {listed} from outside PyPI: that index must be "
        "public and send CORS headers (Access-Control-Allow-Origin). For a private or internal "
        "index, set build.offline: true so the site serves the wheels itself"
    )


# --------------------------------------------------------------------------- step 6: files
def write_files(
    config: Config, selection: FileSelection, site: Path, roles: Roles
) -> tuple[viewer.WireFile, ...]:
    """Copy (or convert) every included file to ``vfs-files/`` and describe it for the page."""
    out: list[viewer.WireFile] = []
    for f in selection.files:
        dest = Path(site) / viewer.VFS_DIR / f.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if f.notebook:
            rel = f.source.relative_to(config.root).as_posix()
            text = notebook_to_py(f.source.read_bytes(), name=rel)
            dest.write_text(text, encoding="utf-8", newline="\n")
        else:
            shutil.copyfile(f.source, dest)
        out.append(
            viewer.WireFile(
                name=f.name,
                vfs_path=viewer.vfs_path(config.files.mount_point, f.name),
                fetch_path=viewer.fetch_path(f.name),
                is_entry=f.name in roles.auto_open,
            )
        )
    return tuple(out)


def _vfs(config: Config, names: Sequence[str]) -> tuple[str, ...]:
    return tuple(viewer.vfs_path(config.files.mount_point, n) for n in names)


# --------------------------------------------------------------------------- step 8: bundle
def copy_bundle(site: Path) -> tuple[str, str]:
    """Copy exlibris-py.{js,css} in as ``exlibris-py.<sha8>.{js,css}``; return the names."""
    names = []
    for ext in ("js", "css"):
        source = viewer.VENDOR / f"exlibris-py.{ext}"
        data = source.read_bytes()
        name = f"exlibris-py.{hashlib.sha256(data).hexdigest()[:8]}.{ext}"
        (Path(site) / name).write_bytes(data)
        names.append(name)
    return names[0], names[1]


# --------------------------------------------------------------------------- sizes
def site_sizes(site: Path, *, engine_dir: str | None) -> dict[str, int]:
    """Bytes per part: the engine's core files, package wheels (and plotly.js), the bundled
    files, and everything else (the viewer, page, notices, headers)."""
    sizes = dict.fromkeys(PARTS, 0)
    core = set(CORE_FILES) | set(OPTIONAL_FILES)
    for path in Path(site).rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(site).as_posix()
        if engine_dir and rel.startswith(f"{engine_dir}/"):
            part = (
                "engine" if path.name in core and path.name != "pyodide-lock.json" else "packages"
            )
        elif rel.startswith("wheels/") or rel.startswith("plotly."):
            part = "packages"
        elif rel.startswith(f"{viewer.VFS_DIR}/"):
            part = "files"
        else:
            part = "viewer"
        sizes[part] += path.stat().st_size
    return sizes
