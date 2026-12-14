"""``collection_mirror()``: a self-contained Pyodide REPL for air-gapped or self-hosted use.

A mirror is a site with no collection behind it: the Pyodide runtime, a set of wheels (the
closure of ``packages``, or the whole Pyodide distribution) and a package index, so a
visitor's ``await micropip.install(...)`` works with no network.

The index is PEP 503 (``simple/<normalized name>/index.html`` with page-relative
``#sha256=`` links), and ``packages.repo-url`` is ``./simple/{package_name}/index.html``. That
is the layout exlibris-py hands micropip 0.11.1 (P1): micropip picks its parser from the
response's ``Content-Type``, which a static host derives from the file extension, and it
refuses relative file URLs in a JSON index, so a PyPI-JSON ``pypi/<name>/json`` index cannot
work from a static host.
"""

from __future__ import annotations

import hashlib
import html
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from packaging.utils import canonicalize_name

from pyodidarian import _output, _ui, _vendoring, headers, licenses, viewer
from pyodidarian import packages as pkgs
from pyodidarian.bind import BindResult, copy_bundle, site_sizes
from pyodidarian.collection import PathLike
from pyodidarian.config import ShareLinks
from pyodidarian.engine import load_lock, select_version
from pyodidarian.errors import ConfigError
from pyodidarian.resolver.environment import target_environment
from pyodidarian.resolver.index import IndexClient
from pyodidarian.resolver.resolve import ClosureEntry, resolve

INDEX_DIR = "simple"
REPO_URL = "./simple/{package_name}/index.html"
MirrorMode = Literal["packages", "full"]


def index_page(project: str, wheels: Sequence[_vendoring.VendoredWheel]) -> str:
    """A PEP 503 project page linking each wheel relative to the page."""
    links = "\n".join(
        f'<a href="../../{html.escape(w.rel)}#sha256={w.sha256}">'
        f"{html.escape(w.entry.file_name)}</a><br>"
        for w in sorted(wheels, key=lambda w: w.entry.file_name)
    )
    return (
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8">'
        f"<title>Links for {html.escape(project)}</title></head>\n"
        f"<body><h1>Links for {html.escape(project)}</h1>\n{links}\n</body></html>\n"
    )


def write_index(site: Path, wheels: Mapping[str, _vendoring.VendoredWheel]) -> list[str]:
    """Write ``simple/<name>/index.html`` for every index wheel, plus ``simple/index.html``.

    Distribution wheels are left out: micropip looks in the site's Pyodide lock first.
    """
    by_project: dict[str, list[_vendoring.VendoredWheel]] = {}
    for wheel in wheels.values():
        if wheel.entry.source != "distribution":
            by_project.setdefault(str(canonicalize_name(wheel.entry.name)), []).append(wheel)
    root = Path(site) / INDEX_DIR
    for project, files in by_project.items():
        (root / project).mkdir(parents=True, exist_ok=True)
        (root / project / "index.html").write_text(index_page(project, files), encoding="utf-8")
    root.mkdir(parents=True, exist_ok=True)
    listing = "\n".join(
        f'<a href="{html.escape(p)}/index.html">{html.escape(p)}</a><br>'
        for p in sorted(by_project)
    )
    (root / "index.html").write_text(
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>Simple index</title></head>\n'
        f"<body>\n{listing}\n</body></html>\n",
        encoding="utf-8",
    )
    return sorted(by_project)


def collection_mirror(
    dest: PathLike,
    packages: str | Sequence[str] | None = None,
    mode: MirrorMode = "packages",
    share_links: ShareLinks = "off",
    pyodide_version: str | None = None,
) -> BindResult:
    """Write a standalone Pyodide REPL site to ``dest``.

    ``mode="packages"`` vendors micropip plus the closure of ``packages`` (Pyodide
    distribution packages and PyPI wheels); ``mode="full"`` also vendors every package in the
    Pyodide distribution. Every download is resumable and verified by sha256; any failure
    stops the mirror and lists every package that failed. ``share_links`` defaults to
    ``"off"``. ``dest`` is replaced only when it is empty or an earlier mirror or site.
    """
    if mode not in ("packages", "full"):
        raise ConfigError(f"mode must be packages or full, not {mode!r}")
    if share_links not in ("open", "fixed", "off"):
        raise ConfigError(f"share_links must be open, fixed or off, not {share_links!r}")
    started = time.monotonic()
    target = _output.check_site_dir(Path(dest))
    version = select_version(pyodide_version)
    lock = load_lock(version)
    items = [packages] if isinstance(packages, str) else list(packages or [])
    closure = resolve(
        ["micropip", *items],
        env=target_environment(version, lock),
        lock=lock,
        index=IndexClient((pkgs.PYPI,)),
        cdn_url=version.cdn_url,
    )
    for message in closure.warnings:
        _ui.warning(message)
    entries: dict[str, ClosureEntry] = {e.name: e for e in closure}
    if mode == "full":
        for name, e in lock.packages.items():
            entries.setdefault(
                name,
                ClosureEntry(
                    name=name,
                    version=e.version,
                    source="distribution",
                    file_name=e.file_name,
                    url=version.cdn_url + e.file_name,
                    path=None,
                    sha256=e.sha256,
                    depends=e.depends,
                ),
            )
    _ui.info(f"Mirroring Pyodide {version.version} with {len(entries)} package(s) into {target}")
    engine_dir = _vendoring.engine_dir(version)
    with _output.staged(target) as site:
        _vendoring.vendor_runtime(version, site)
        vendored = _vendoring.vendor_wheels(list(entries.values()), site, version)
        _vendoring.write_site_lock(site, version, _vendoring.site_lock(lock, vendored, version))
        projects = write_index(site, vendored)
        bundle = copy_bundle(site)
        hashed = list(bundle)
        head = [viewer.THEME_SCRIPT, viewer.SPLASH_STYLE, viewer.DEFAULT_FAVICON]
        if "plotly" in vendored:
            js = _vendoring.extract_plotly_js(vendored["plotly"].path)
            if js is not None:
                name = f"plotly.{hashlib.sha256(js).hexdigest()[:8]}.min.js"
                (site / name).write_bytes(js)
                hashed.append(name)
                head.append(viewer.offline_script(f"./{name}"))
        title = f"Pyodide {version.version}"
        config = viewer.ViewerConfig(
            engine_version=version.version,
            project_name=title,
            engine_base_url=f"./{engine_dir}/",
            packages=viewer.WirePackages(repo_url=REPO_URL),
            mount_point="/home/pyodide",
            auto_open=(),
            share_links=share_links,
            offline=True,  # a mirror never asks another origin, even for a link's packages
        )
        page = viewer.Page(
            title=title,
            head=(*head, viewer.config_script(config)),
            splash=viewer.splash_html(title, "Loading Python…"),
            scripts=(viewer.splash_script(),),
            css_href=f"./{bundle[1]}",
            js_src=f"./{bundle[0]}",
        )
        (site / "index.html").write_text(viewer.render_page(page), encoding="utf-8")
        notices = [
            licenses.PackageNotice(
                name=w.entry.name,
                version=w.entry.version,
                license=licenses.wheel_license(w.path),
                source=licenses.package_source(w.entry, lock=lock, pyodide_version=version.version),
                shipped=True,
            )
            for w in sorted(vendored.values(), key=lambda w: w.entry.name)
        ]
        licenses.write_licenses(site, version=version, offline=True, notices=notices)
        # Sites on other origins may install from the mirror: its index and its wheels.
        rules = headers.cache_rules(
            engine_dir=engine_dir,
            hashed=hashed,
            no_cache=["/simple/*"],
            cors=["/simple/*", f"/{engine_dir}/*.whl"],
        )
        headers.write_headers(site, rules, isolation=headers.ISOLATION_NAMES)
        # A mirror has no service worker, so it writes the kill switch, as every site does.
        (site / headers.SW_FILE).write_text(headers.kill_switch(), encoding="utf-8")
        _output.write_marker(site)
        sizes = site_sizes(site, engine_dir=engine_dir)
    result = BindResult(
        output=target,
        size_by_part=sizes,
        packages=tuple(sorted(e.pin for e in entries.values())),
        offline=True,
        lock_updated=False,
    )
    _ui.success(
        f"Mirrored Pyodide {version.version} into {target} in {time.monotonic() - started:.1f} s: "
        f"{_ui.human_size(result.total)}, {len(entries)} package(s), "
        f"{len(projects)} in the package index"
    )
    return result
