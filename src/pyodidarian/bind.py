"""``bind()``: build a collection into a static site.

The pipeline, in order (the design spec's twelve steps):

1. Load and validate ``_pyodidarian.yml``; check that ``auto-open``, ``auto-run`` and
   ``startup-script`` name included files; pick the Pyodide version.
2. Guard the output directory (see :mod:`pyodidarian._output`).
3. Build into ``<output>.tmp-<pid>`` and swap it in only on success.
4. Resolve through ``pylock.pyodidarian.toml``; copy local and GitHub wheels to
   ``wheels/<sha8>/``.
5. Engine: the CDN online; offline, the runtime and every wheel under ``pyodide/<version>/``
   with a site ``pyodide-lock.json``, micropip for the console, and plotly.js when plotly
   is installed.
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
import re
import shutil
import tempfile
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from pyodidarian import _output, _ui, _vendoring, headers, licenses, lockfile, packages, viewer
from pyodidarian import brand as branding
from pyodidarian.collection import PathLike, require_root
from pyodidarian.config import CONFIG_NAME, Config, Theme, emit_warnings, load_config
from pyodidarian.engine import CORE_FILES, OPTIONAL_FILES, PyodideVersion
from pyodidarian.errors import ConfigError
from pyodidarian.files import FileSelection, notebook_to_py, select_files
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


def _load_first(order: Sequence[ClosureEntry], edges: Mapping[str, Collection[str]]) -> set[str]:
    """The entries not from the distribution that a distribution package depends on through
    ``edges`` (a PyPI release the resolver took over the distribution's, or a local, GitHub or
    extra-index build of a distribution name), with every entry not from the distribution that
    they depend on. ``loadPackage`` skips a dependency that is already loaded and otherwise
    loads the distribution's copy ("To override a dependency, load the custom package first"),
    after which micropip refuses the pin, so these are installed before the distribution
    packages are named."""
    by_name = {e.name: e for e in order}
    stack = [d for e in order if e.source == "distribution" for d in edges.get(e.name, ())]
    first: set[str] = set()
    while stack:
        entry = by_name.get(stack.pop())
        if entry is None or entry.source == "distribution" or entry.name in first:
            continue
        first.add(entry.name)
        stack.extend(entry.depends)
    return first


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
    used; ``bind`` always passes them. Online, an entry not from the distribution that a
    distribution package depends on through those edges (a PyPI release the resolver took
    over the distribution's) comes first, with the entries not from the distribution that it
    depends on: ``loadPackage`` skips a dependency already loaded, but would otherwise load
    the distribution's copy, which micropip then refuses to replace.
    """
    order = dependency_order(closure)
    if offline:
        if roots is not None:
            return [e.name for e in order if e.name in roots]
        depended = {d for e in closure for d in e.depends}
        return [e.name for e in order if e.name not in depended]
    edges = lock_depends if lock_depends is not None else {e.name: e.depends for e in closure}
    named = _distribution_roots(order, edges, set(roots or ()))
    specs: dict[str, str] = {}
    for e in order:
        if e.source == "pypi":
            from_pypi = (e.index_url or pypi) == pypi
            specs[e.name] = e.pin if from_pypi or e.url is None else e.url
        elif e.source in ("local", "github"):
            specs[e.name] = wheel_urls[e.name]
    first = _load_first(order, edges)
    return (
        [spec for name, spec in specs.items() if name in first]
        + named
        + [spec for name, spec in specs.items() if name not in first]
    )


def console_packages(
    closure: Closure, lock: PyodideLock, version: PyodideVersion
) -> tuple[ClosureEntry, ...]:
    """The distribution's ``micropip``, and whatever it depends on, that an offline site's
    closure lacks; nothing when the Pyodide lock has no micropip.

    exlibris's Pyodide driver loads micropip on an offline site only when the site lock lists
    it, and then gives it no index (P1 Task 7a). Carrying it lets a visitor ``import
    micropip`` in the console, and ``await micropip.install(...)`` then adds exactly the
    packages the site carries (parent spec, "Offline sites and share links"). These entries
    are vendored and listed in the site lock and ``PACKAGES.md``, never in
    ``packages.install`` or the collection's lock.
    """
    if lock.get("micropip") is None:
        return ()
    present = {e.name for e in closure}
    return tuple(
        ClosureEntry(
            name=e.name,
            version=e.version,
            source="distribution",
            file_name=e.file_name,
            url=version.cdn_url + e.file_name,
            path=None,
            sha256=e.sha256,
            depends=e.depends,
        )
        for e in lock.closure(["micropip"])
        if e.name not in present
    )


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
    config: Config,
    selection: FileSelection,
    site: Path,
    roles: Roles,
    *,
    directory: Path | None = None,
) -> tuple[viewer.WireFile, ...]:
    """Copy (or convert) every included file to ``vfs-files/`` and describe it for the page.

    ``directory`` writes the files there instead of into ``site/vfs-files/``: watch mode
    fills a fresh directory and swaps it in only when every file is written."""
    target = Path(site) / viewer.VFS_DIR if directory is None else Path(directory)
    out: list[viewer.WireFile] = []
    for f in selection.files:
        dest = target / f.name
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


# --------------------------------------------------------------------------- results
@dataclass(frozen=True)
class BindResult:
    """What :func:`bind` built. ``size_by_part`` has the keys ``engine``, ``packages``,
    ``files`` and ``viewer`` (bytes); ``packages`` are the installed pins."""

    output: Path
    size_by_part: dict[str, int]
    packages: tuple[str, ...]
    offline: bool
    lock_updated: bool

    @property
    def total(self) -> int:
        return sum(self.size_by_part.values())

    def __repr__(self) -> str:
        parts = ", ".join(f"{k} {_ui.human_size(v)}" for k, v in self.size_by_part.items())
        return (
            f"BindResult({self.output}: {_ui.human_size(self.total)} ({parts}); "
            f"{len(self.packages)} packages; {'offline' if self.offline else 'online'}; "
            f"lock {'updated' if self.lock_updated else 'unchanged'})"
        )


# --------------------------------------------------------------------------- page
@dataclass(frozen=True)
class SitePage:
    """Everything ``index.html`` is made of except the viewer config, so watch mode can
    render it again after a files-only change."""

    page: viewer.Page

    def html(self, config: viewer.ViewerConfig) -> str:
        head = (*self.page.head, viewer.config_script(config))
        return viewer.render_page(replace(self.page, head=head))


def _og_image(config: Config, site: Path, base: str | None) -> str | None:
    value = config.ui.meta.og_image
    if value is None:
        return None
    if value.startswith(("http://", "https://")):
        return branding.site_url(value, "ui.meta.og-image")
    source = config.root / value
    if not source.is_file():
        raise ConfigError(f"`ui.meta.og-image` names {value}, which does not exist")
    if base is None:
        _ui.warning(
            "Skipping `ui.meta.og-image`: link previews need an absolute URL; set "
            "`ui.meta.site-url` to the address the site is published at"
        )
        return None
    name = f"og-image{source.suffix.lower()}"
    (site / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, site / "assets" / name)
    return f"{base}/assets/{name}"


def build_page(
    config: Config,
    site: Path,
    *,
    brand: branding.Brand | None,
    offline: bool,
    bundle: tuple[str, str],
    extra_head: Sequence[str] = (),
    theme: Theme = "auto",
) -> SitePage:
    """Apply the brand, custom CSS and meta tags; return the page minus its config.

    ``theme`` is :func:`pyodidarian.brand.site_theme`'s answer, resolved once by the caller so
    that the page and the viewer config agree."""
    styled = branding.apply_brand(brand, site, offline=offline)
    title = config.ui.meta.title or config.project.name
    base = branding.site_url(config.ui.meta.site_url)
    head = [
        # First, so a visitor's stored scheme is on <html> before the splash is drawn.
        viewer.THEME_SCRIPT,
        viewer.SPLASH_STYLE,
        *viewer.meta_tags(
            description=config.ui.meta.description or config.project.description or None,
            title=title,
            og_image=_og_image(config, site, base),
            og_type=config.ui.meta.og_type,
            twitter_card=config.ui.meta.twitter_card,
        ),
    ]
    if not styled.favicon:
        head.append(viewer.DEFAULT_FAVICON)
    head += [*styled.head, *extra_head]
    after_css = list(styled.after_css)
    if config.ui.custom_css:
        (site / "assets").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(config.root / config.ui.custom_css, site / "assets" / "custom.css")
        after_css.append('<link rel="stylesheet" href="assets/custom.css">')
    page = viewer.Page(
        title=title,
        head=tuple(head),
        after_css=tuple(after_css),
        splash=viewer.splash_html(
            title,
            config.ui.loading.message,
            styled.logo_src,
            custom_html=config.ui.loading.custom_html,
            logo_dark_src=styled.logo_dark_src,
            light_colors=branding.light_colors(brand),
        ),
        scripts=(viewer.splash_script(),),
        css_href=f"./{bundle[1]}",
        js_src=f"./{bundle[0]}",
        theme=theme,
    )
    return SitePage(page)


# --------------------------------------------------------------------------- report
def _report(result: BindResult, root: Path, seconds: float) -> None:
    try:
        shown = result.output.relative_to(root).as_posix()
    except ValueError:
        shown = str(result.output)
    parts = result.size_by_part
    engine = (
        f"engine {_ui.human_size(parts['engine'])}"
        if result.offline
        else "engine from the Pyodide CDN"
    )
    _ui.success(
        f"Built {shown} in {seconds:.1f} s: {_ui.human_size(result.total)} ({engine}, "
        f"packages {_ui.human_size(parts['packages'])}, files {_ui.human_size(parts['files'])}, "
        f"viewer {_ui.human_size(parts['viewer'])})"
    )


# --------------------------------------------------------------------------- the pipeline
@dataclass(frozen=True)
class Built:
    """A finished build, with what watch mode needs to refresh its files in place."""

    result: BindResult
    viewer_config: viewer.ViewerConfig
    page: SitePage
    engine_dir: str | None


def input_problems(config: Config) -> list[str]:
    """Every file ``_pyodidarian.yml`` names that is missing or unusable, found without the
    network: the brand, ``ui.custom-css``, a local ``ui.meta.og-image``, the requirements file
    and each ``packages.local`` project. ``bind`` stops on them before building;
    ``diagnose_collection`` reports the same list."""
    problems: list[str] = []
    try:
        branding.load_brand(config)
    except ConfigError as err:
        where = "" if err.source == CONFIG_NAME else f"{err.source}: "
        problems += [f"{where}{p}" for p in err.problems]
    og_image = config.ui.meta.og_image
    if og_image and og_image.startswith(("http://", "https://")):
        og_image = None
    for key, value in (
        ("ui.custom-css", config.ui.custom_css),
        ("ui.meta.og-image", og_image),
        ("packages.requirements-file", config.packages.requirements_file),
    ):
        if value and not (config.root / value).is_file():
            problems.append(f"`{key}` names {value}, which does not exist")
    requirements_file = config.packages.requirements_file
    if requirements_file and (config.root / requirements_file).is_file():
        try:
            packages.requirement_inputs(config, warn=False)
        except ConfigError as err:
            problems += err.problems
    for entry in config.packages.local:
        where = config.root / entry
        if not ((where / "pyproject.toml").is_file() or (where / "setup.py").is_file()):
            problems.append(
                f"`packages.local` names {entry}, which has no pyproject.toml or setup.py"
            )
    return problems


def _check_inputs(config: Config) -> tuple[FileSelection, Roles, branding.Brand | None]:
    """The files, the roles and the brand, or one :class:`ConfigError` with every problem
    (the roles' and the named files'), so one run of ``bind`` shows them all."""
    selection = select_files(config)
    for pattern in selection.unmatched:
        _ui.warning(f"files.include pattern {pattern!r} matches no file")
    problems: list[str] = []
    roles: Roles | None = None
    try:
        roles = resolve_roles(config, selection)
    except ConfigError as err:
        problems += err.problems
    problems += input_problems(config)
    if problems or roles is None:
        raise ConfigError(problems)
    return selection, roles, branding.load_brand(config)


# Paths only a build writes. Their names change with a version, a hash or the file list, so a
# previous build's copy is stale by definition and `clean: false` never carries it over.
_BUILD_OWNED_DIRS = (
    "vfs-files/",
    "pyodide/",
    "wheels/",
    "LICENSES/",
    "assets/brand/",
    "assets/fonts/",
)
_BUILD_OWNED_FILES = re.compile(
    r"^(?:exlibris-py\.[^/]+|plotly\.[^/]+\.min\.js|assets/og-image\.[^/]+)$"
)


def _build_owned(rel: str) -> bool:
    return (
        rel in (_output.MARKER, headers.SW_FILE)
        or rel.startswith(_BUILD_OWNED_DIRS)
        or bool(_BUILD_OWNED_FILES.match(rel))
    )


def _netlify_tomls(root: Path) -> list[Path]:
    """The netlify.toml files Netlify may read for this collection: its own and, when it is
    in a subdirectory of a git repository, the repository root's (Netlify's default base
    directory)."""
    dirs = [root]
    repo = _output.repo_root(root)
    if repo is not None and repo != root:
        dirs.append(repo)
    return [d / "netlify.toml" for d in dirs if (d / "netlify.toml").is_file()]


def _carry_over(previous: Path, site: Path) -> int:
    """Copy files from the previous site that this build did not write (``clean: false``),
    except anything under a path the build owns (:func:`_build_owned`): an old bundle, an
    old Pyodide version or wheel, or the ``vfs-files/`` copy of a file no longer included."""
    kept = 0
    for path in previous.rglob("*"):
        rel = path.relative_to(previous)
        if not path.is_file() or _build_owned(rel.as_posix()):
            continue
        dest = site / rel
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        kept += 1
    return kept


def build_site(
    config: Config,
    *,
    offline: bool | None = None,
    upgrade: bool = False,
    locked: bool = False,
    clean: bool | None = None,
) -> Built:
    """Run the pipeline for an already-loaded config (``bind`` and watch mode use it)."""
    started = time.monotonic()
    offline = config.build.offline if offline is None else offline
    clean = config.build.clean if clean is None else clean
    target_dir = _output.check_output_dir(config)
    selection, roles, brand = _check_inputs(config)
    # Resolved once, so a dark brand's warning is said once and the page agrees with the config.
    theme = branding.site_theme(config.ui.theme, brand)
    target = packages.load_target(config)
    version: PyodideVersion = target.version
    _ui.info(
        f"Building {config.project.name} (Pyodide {version.version}, "
        f"{'offline' if offline else 'online'})"
    )
    with _output.staged(target_dir) as site:
        with tempfile.TemporaryDirectory(prefix="pyodidarian-wheels-") as tmp:
            # GitHub packages at the locked commit, git-versioned local packages at the locked
            # version (P6a decision `local-packages-keep-their-locked-version`).
            commits = lockfile.locked_commits(config, upgrade=upgrade)
            versions = lockfile.locked_versions(config, upgrade=upgrade)
            local_wheels = packages.build_package_wheels(
                config, Path(tmp), commits=commits, versions=versions
            )
            lock_result = lockfile.ensure_lock(
                config, upgrade=upgrade, locked=locked, local_wheels=local_wheels, target=target
            )
            closure = lock_result.closure
            for message in closure.warnings:
                _ui.warning(message)
            built = _vendoring.copy_built_wheels(
                [e for e in closure if e.source in ("local", "github")], site
            )
        engine_dir = _vendoring.engine_dir(version) if offline else None
        extra_head: list[str] = []
        hashed: list[str] = []
        shipped: dict[str, Path] = {name: w.path for name, w in built.items()}
        console: tuple[ClosureEntry, ...] = ()
        if offline:
            _vendoring.vendor_runtime(version, site)
            # micropip for the console, even when nothing the collection asked for needs it.
            console = console_packages(closure, target.lock, version)
            vendored = _vendoring.vendor_wheels(
                [*(e for e in closure if e.source in ("distribution", "pypi")), *console],
                site,
                version,
            )
            shipped.update({name: w.path for name, w in vendored.items()})
            _vendoring.write_site_lock(
                site, version, _vendoring.site_lock(target.lock, {**vendored, **built}, version)
            )
            base_url = f"./{engine_dir}/"
            if "plotly" in shipped:
                js = _vendoring.extract_plotly_js(shipped["plotly"])
                if js is not None:
                    name = f"plotly.{hashlib.sha256(js).hexdigest()[:8]}.min.js"
                    (site / name).write_bytes(js)
                    hashed.append(name)
                    extra_head.append(viewer.offline_script(f"./{name}"))
        else:
            base_url = version.cdn_url
        install = install_list(
            closure,
            offline=offline,
            wheel_urls={name: w.rel for name, w in built.items()},
            pypi=packages.PYPI,
            roots=requested_names(config, closure),
            lock_depends=distribution_depends(closure, target.lock),
        )
        if not offline:
            message = browser_index_warning(closure, pypi=packages.PYPI)
            if message:
                _ui.warning(message)
        files = write_files(config, selection, site, roles)
        viewer_config = viewer.ViewerConfig(
            engine_version=version.version,
            project_name=config.project.name,
            panels=viewer.WirePanels.from_config(config.repl.panels),
            engine_base_url=base_url,
            # Offline, the site names no index at all: a package it does not carry ends with a
            # ✗ in the browser, never a request to another origin (parent spec).
            packages=viewer.WirePackages(
                install=tuple(install),
                repos=()
                if offline
                else tuple(viewer.micropip_index_url(u) for u in config.packages.index_urls),
            ),
            files=files,
            mount_point=config.files.mount_point,
            auto_open=_vfs(config, roles.auto_open),
            auto_run=_vfs(config, roles.auto_run),
            startup_script=(
                viewer.vfs_path(config.files.mount_point, roles.startup_script)
                if roles.startup_script
                else None
            ),
            share_links=config.repl.share_links,
            offline=offline,
            persist_edits=config.repl.persist_edits,
            theme=theme,
        )
        bundle = copy_bundle(site)
        hashed += list(bundle)
        if config.build.service_worker:
            extra_head.append(headers.REGISTRATION)
        site_page = build_page(
            config,
            site,
            brand=brand,
            offline=offline,
            bundle=bundle,
            extra_head=extra_head,
            theme=theme,
        )
        (site / "index.html").write_text(site_page.html(viewer_config), encoding="utf-8")
        notices = [
            licenses.PackageNotice(
                name=e.name,
                version=e.version,
                license=licenses.wheel_license(shipped[e.name]) if e.name in shipped else "",
                source=licenses.package_source(
                    e, lock=target.lock, pyodide_version=version.version
                ),
                shipped=e.name in shipped,
            )
            for e in (*closure, *console)
        ]
        licenses.write_licenses(site, version=version, offline=offline, notices=notices)
        rules = headers.cache_rules(engine_dir=engine_dir, hashed=hashed)
        isolation = headers.ISOLATION_NAMES
        for netlify in _netlify_tomls(config.root):
            # _headers is the only place pyodidarian puts COOP/COEP and cache rules, and the
            # netlify.toml circulate_via_netlify writes sets none. Netlify joins a header both
            # files set, so what a hand-written netlify.toml already sets stays out of _headers,
            # one header at a time (a file that sets only COOP keeps COEP here).
            carried = headers.netlify_cache_paths(netlify)
            rules = [rule for rule in rules if rule.path not in carried]
            isolation = isolation - headers.netlify_sets_isolation(netlify)
        headers.write_headers(site, rules, isolation=isolation)
        if config.build.service_worker:
            worker = headers.render_service_worker(headers.build_id(site))
            (site / headers.SW_FILE).write_text(worker, encoding="utf-8")
        else:
            # Every build without the worker writes the kill switch: CI builds from scratch, so
            # "an earlier deploy registered a worker" cannot be detected (parent spec).
            (site / headers.SW_FILE).write_text(headers.kill_switch(), encoding="utf-8")
        if not clean and target_dir.is_dir():
            kept = _carry_over(target_dir, site)
            if kept:
                _ui.info(f"Kept {kept} file(s) from the previous build (build.clean: false)")
        _output.write_marker(site)
        sizes = site_sizes(site, engine_dir=engine_dir)
    result = BindResult(
        output=target_dir,
        size_by_part=sizes,
        packages=tuple(sorted(e.pin for e in closure)),
        offline=offline,
        lock_updated=lock_result.updated,
    )
    _report(result, config.root, time.monotonic() - started)
    return Built(result, viewer_config, site_page, engine_dir)


def refresh_files(config: Config, built: Built) -> Built:
    """Steps 6-8 in place, for watch mode: rewrite ``vfs-files/`` and the page.

    The new files go into a sibling of ``vfs-files/`` that is swapped in only once every one
    is written, the way a full build is (:func:`_output.staged`). A notebook saved half-way,
    or a file an editor is replacing, raises here and leaves the files and page the preview
    serves as they were (design spec: a failed rebuild keeps serving the last good build)."""
    selection = select_files(config)
    roles = resolve_roles(config, selection)
    site = built.result.output
    with _output.staged(site / viewer.VFS_DIR) as fresh:
        files = write_files(config, selection, site, roles, directory=fresh)
    viewer_config = replace(
        built.viewer_config,
        files=files,
        auto_open=_vfs(config, roles.auto_open),
        auto_run=_vfs(config, roles.auto_run),
        startup_script=(
            viewer.vfs_path(config.files.mount_point, roles.startup_script)
            if roles.startup_script
            else None
        ),
    )
    (site / "index.html").write_text(built.page.html(viewer_config), encoding="utf-8")
    result = replace(built.result, size_by_part=site_sizes(site, engine_dir=built.engine_dir))
    return replace(built, result=result, viewer_config=viewer_config)


def bind(
    path: PathLike = ".",
    offline: bool | None = None,
    upgrade: bool = False,
    locked: bool = False,
    clean: bool | None = None,
) -> BindResult:
    """Build the collection at ``path`` into its output directory (``build.output-dir``).

    ``offline`` overrides ``build.offline``: True vendors the Pyodide runtime and every wheel
    so the site makes no request to another origin. ``upgrade`` re-resolves to the newest
    versions; ``locked`` fails when ``pylock.pyodidarian.toml`` is missing or out of date
    (for CI). ``clean`` overrides ``build.clean``; False keeps files from the previous build
    that this one does not write (a ``CNAME``, say).

    The previous site is replaced only after the new one is complete: a failure or Ctrl+C
    leaves it as it was.
    """
    root = require_root(path)
    config = load_config(root)
    emit_warnings(config)
    return build_site(config, offline=offline, upgrade=upgrade, locked=locked, clean=clean).result
