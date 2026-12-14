"""The viewer config exlibris-py reads at boot, and the host page it is injected into.

The config is exlibris's wire format (``viewer-config.schema.json``, schema-version 1): kebab-case
keys, validated by the bundle at boot. It is written into the page as one inline
``<script>window.__VIEWER_CONFIG__=…</script>``. Every value that reaches the page is escaped or
validated: JSON is made safe for a ``<script>`` element (``<``, ``>``, ``&``, U+2028 and U+2029
become ``\\uXXXX`` escapes, which JavaScript reads back as the same characters), text is
HTML-escaped, and the template is filled by literal replacement, never by a regular expression.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from importlib import resources
from typing import Any
from urllib.parse import quote

from pyodidarian.config import PanelsConfig, ShareLinks, Theme
from pyodidarian.errors import BuildError

SCHEMA_VERSION = 1
ENGINE = "pyodide"
VFS_DIR = "vfs-files"
VENDOR = resources.files("pyodidarian") / "_vendor" / "exlibris"

HEAD = "<!-- pyodidarian:head -->"
AFTER_CSS = "<!-- pyodidarian:after-css -->"
SPLASH = "<!-- pyodidarian:splash -->"
SCRIPTS = "<!-- pyodidarian:scripts -->"
TITLE = "<title>pyodidarian</title>"
CSS_REF = 'href="./exlibris-py.css"'
JS_REF = 'src="./exlibris-py.js"'
HTML_OPEN = '<html lang="en">'
PINNED = ("light", "dark")
SAFE_IN_DATA_URL = " =:/,.()'"  # kept as written, so the icon stays short

# pyodidarian's own icon, for a site without a favicon. Inline, so the site needs no extra file
# and no browser asks for /favicon.ico.
_ICON = resources.files("pyodidarian") / "_templates" / "site" / "favicon.svg"
DEFAULT_FAVICON = (
    '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,'
    f'{quote(_ICON.read_text(encoding="utf-8").strip(), safe=SAFE_IN_DATA_URL)}">'
)


# --------------------------------------------------------------------------- wire config
@dataclass(frozen=True)
class WireFile:
    """One bundled file: fetched from ``fetch_path`` at boot and written to ``vfs_path``.

    ``name`` is the display name exlibris shows while it seeds the files ("Adding <name>..."):
    the file's path relative to ``mount-point`` (``data/a.csv``), never its basename, so
    ``a/x.py`` and ``b/x.py`` stay apart.
    """

    name: str
    vfs_path: str
    fetch_path: str
    is_entry: bool = False

    def to_wire(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "vfs-path": self.vfs_path,
            "fetch-path": self.fetch_path,
        }
        if self.is_entry:
            out["is-entry"] = True
        return out


@dataclass(frozen=True)
class WirePackages:
    install: tuple[str, ...] = ()
    repos: tuple[str, ...] = ()  # an online site's packages.index-urls, searched after PyPI
    repo_url: str | None = None  # a micropip index template, for mirrors


@dataclass(frozen=True)
class WirePanels:
    editor: bool = True
    terminal: bool = True
    files: bool = True
    plot: bool = True
    environment: bool = True

    @classmethod
    def from_config(cls, panels: PanelsConfig) -> WirePanels:
        return cls(panels.editor, panels.terminal, panels.files, panels.plot, panels.environment)


@dataclass(frozen=True)
class ViewerConfig:
    """What the page tells exlibris-py; :meth:`to_wire` gives the schema's kebab-case dict."""

    engine_version: str
    project_name: str
    panels: WirePanels = field(default_factory=WirePanels)
    engine_base_url: str | None = None
    packages: WirePackages = field(default_factory=WirePackages)
    files: tuple[WireFile, ...] = ()
    mount_point: str | None = None
    auto_open: tuple[str, ...] | None = None
    auto_run: tuple[str, ...] = ()
    startup_script: str | None = None
    share_links: ShareLinks = "open"
    offline: bool = False  # no request to another origin, even for a share link's packages
    persist_edits: bool = True
    theme: Theme = "auto"  # light or dark pins the site and hides the Settings gear

    def to_wire(self) -> dict[str, Any]:
        wire: dict[str, Any] = {
            "schema-version": SCHEMA_VERSION,
            "engine": ENGINE,
            "engine-version": self.engine_version,
            "project-name": self.project_name,
        }
        if self.engine_base_url is not None:
            wire["engine-base-url"] = self.engine_base_url
        packages: dict[str, Any] = {}
        if self.packages.install:
            packages["install"] = list(self.packages.install)
        if self.packages.repos:
            packages["repos"] = list(self.packages.repos)
        if self.packages.repo_url is not None:
            packages["repo-url"] = self.packages.repo_url
        if packages:
            wire["packages"] = packages
        wire["files"] = [f.to_wire() for f in self.files]
        if self.mount_point is not None:
            wire["mount-point"] = self.mount_point
        wire["panels"] = {
            "editor": self.panels.editor,
            "terminal": self.panels.terminal,
            "files": self.panels.files,
            "plot": self.panels.plot,
            "environment": self.panels.environment,
        }
        if self.auto_open is not None:
            wire["auto-open"] = list(self.auto_open)
        wire["auto-run"] = list(self.auto_run)
        if self.startup_script is not None:
            wire["startup-script"] = self.startup_script
        wire["share-links"] = self.share_links
        wire["offline"] = self.offline
        # The viewer keeps visitors' editor files in their browser unless this is false.
        wire["persist-edits"] = self.persist_edits
        # Absent, exlibris leaves the scheme to each visitor and shows its Settings gear.
        if self.theme != "auto":
            wire["theme"] = self.theme
        return wire


def micropip_index_url(url: str) -> str:
    """An index URL as micropip needs it: without a trailing slash, unless it is a
    ``{package_name}`` template. micropip 0.11.1 builds ``f"{url}/{name}/"`` from any other
    URL, so ``.../simple/`` would become ``.../simple//tabulate/``."""
    return url if "{package_name}" in url else url.rstrip("/")


def vfs_path(mount_point: str, name: str) -> str:
    """``('/home/pyodide', 'data/a.csv')`` -> ``'/home/pyodide/data/a.csv'``."""
    return f"{mount_point.rstrip('/')}/{name}"


def fetch_path(name: str, *, directory: str = VFS_DIR) -> str:
    """The page-relative URL of a bundled file, percent-encoded one segment at a time.

    ``'data/my data #1.csv'`` -> ``'vfs-files/data/my%20data%20%231.csv'``: a space, ``#``, ``?``,
    ``%`` or a non-ASCII letter would otherwise end or corrupt the URL.
    """
    return "/".join([directory, *(quote(part, safe="") for part in name.split("/"))])


# --------------------------------------------------------------------------- injection
_GLOBAL = re.compile(r"^__[A-Z_]+__$")
_SCRIPT_ESCAPES = {
    "<": "\\u003c",
    ">": "\\u003e",
    "&": "\\u0026",
    "\u2028": "\\u2028",  # U+2028 LINE SEPARATOR
    "\u2029": "\\u2029",  # U+2029 PARAGRAPH SEPARATOR
}


def script_json(value: Any) -> str:
    """JSON that is safe inside an inline ``<script>`` element."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return "".join(_SCRIPT_ESCAPES.get(ch, ch) for ch in text)


def inline_global(name: str, value: Any) -> str:
    """``<script>window.NAME=<json>;</script>`` for one of exlibris's page globals."""
    if not _GLOBAL.match(name):
        raise ValueError(f"{name!r} is not a page global name")
    return f"<script>window.{name}={script_json(value)};</script>"


def config_script(config: ViewerConfig) -> str:
    return inline_global("__VIEWER_CONFIG__", config.to_wire())


def offline_script(plotly_js: str) -> str:
    """exlibris-py's offline global: where the vendored plotly.js lives, relative to the page."""
    return inline_global("__VIEWER_OFFLINE__", {"plotlyJs": plotly_js})


# --------------------------------------------------------------------------- page
@dataclass(frozen=True)
class Page:
    """The pieces of a host page. Every string here is already escaped or validated."""

    title: str
    head: tuple[str, ...] = ()
    after_css: tuple[str, ...] = ()
    splash: str = ""
    scripts: tuple[str, ...] = ()
    css_href: str = "./exlibris-py.css"
    js_src: str = "./exlibris-py.js"
    theme: str = "auto"  # light or dark: written on <html> as data-theme


def host_template() -> str:
    """pyodidarian's own page template, vendored next to the bundle."""
    return (VENDOR / "host.html").read_text(encoding="utf-8")


def _replace_once(text: str, old: str, new: str) -> str:
    count = text.count(old)
    if count != 1:
        raise BuildError(
            f"the host page template has {count} copies of {old!r}, where it needs exactly one; "
            "restore src/pyodidarian/_vendor/exlibris/host.html"
        )
    return text.replace(old, new)


def render_page(page: Page, template: str | None = None) -> str:
    """Fill the host template. Literal replacement only: nothing in ``page`` is re-read as a
    pattern, so backslashes and ``$1`` in a title or description reach the page unchanged."""
    text = template if template is not None else host_template()
    if page.theme != "auto":
        # A pinned site says so in the page itself: its loading screen is drawn in that
        # scheme before any script runs.
        if page.theme not in PINNED:
            raise ValueError(f"theme must be auto, light or dark, not {page.theme!r}")
        text = _replace_once(text, HTML_OPEN, f'<html lang="en" data-theme="{page.theme}">')
    text = _replace_once(text, TITLE, f"<title>{html.escape(page.title)}</title>")
    text = _replace_once(text, CSS_REF, f'href="{html.escape(page.css_href)}"')
    text = _replace_once(text, JS_REF, f'src="{html.escape(page.js_src)}"')
    text = _replace_once(text, HEAD, "\n".join(page.head))
    text = _replace_once(text, AFTER_CSS, "\n".join(page.after_css))
    text = _replace_once(text, SPLASH, page.splash)
    return _replace_once(text, SCRIPTS, "\n".join(page.scripts))


def meta_tags(
    *,
    description: str | None,
    title: str,
    og_image: str | None = None,
    og_type: str = "website",
    twitter_card: str = "summary",
) -> list[str]:
    """``<meta>`` tags for a page. ``og_image`` must already be an absolute URL."""

    def attr(value: str) -> str:
        return html.escape(value, quote=True)

    tags = [f'<meta property="og:title" content="{attr(title)}">']
    if description:
        tags.insert(0, f'<meta name="description" content="{attr(description)}">')
        tags.append(f'<meta property="og:description" content="{attr(description)}">')
    tags.append(f'<meta property="og:type" content="{attr(og_type)}">')
    if og_image:
        tags.append(f'<meta property="og:image" content="{attr(og_image)}">')
    tags.append(f'<meta name="twitter:card" content="{attr(twitter_card)}">')
    return tags


SPLASH_STYLE = """<style>
#pyodidarian-loading {
  position: fixed; inset: 0; z-index: 1000; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 1rem;
  background: var(--bg-primary, #ffffff); color: var(--text-primary, #333333);
  font-family: var(--font-body, system-ui, sans-serif);
}
#pyodidarian-loading.hidden { display: none; }
#pyodidarian-loading img { max-width: 160px; max-height: 160px; }
#pyodidarian-title { font-size: 1.4rem; font-weight: 600; }
#pyodidarian-status button { margin-left: 0.5rem; }
.pyodidarian-spinner {
  width: 40px; height: 40px; border-radius: 50%;
  border: 4px solid var(--bg-secondary, #eeeeee); border-top-color: var(--accent-color, #b84130);
  animation: pyodidarian-spin 1s linear infinite;
}
@keyframes pyodidarian-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .pyodidarian-spinner { animation: none; } }
.pyodidarian-logo-dark { display: none; }
@media (prefers-color-scheme: dark) {
  :where(:root:not([data-theme="light"])) .pyodidarian-logo-light { display: none; }
  :where(:root:not([data-theme="light"])) .pyodidarian-logo-dark { display: block; }
}
:where(:root[data-theme="dark"]) .pyodidarian-logo-light { display: none; }
:where(:root[data-theme="dark"]) .pyodidarian-logo-dark { display: block; }
</style>"""

# exlibris keeps a visitor's Light or Dark choice in localStorage and marks the page with
# data-theme on <html> (exlibris ARCHITECTURE.md, "Theming contract"). The loading screen is
# drawn before the bundle runs, so the page reads the choice itself, first thing in <head>.
# A pinned page already has the attribute and is left alone; storage that is refused, as in
# a frame without same-origin access, leaves the page following the system. The same
# script as webrarian's.
THEME_SCRIPT = (
    "<script>(function () { try { var root = document.documentElement; "
    'if (!root.hasAttribute("data-theme")) { '
    'var stored = localStorage.getItem("exlibris-theme:" + location.origin + '
    'location.pathname.replace(/\\/index\\.html$/, "/")); '
    'if (stored === "light" || stored === "dark") root.setAttribute("data-theme", stored); '
    "} } catch (e) {} })();</script>"
)


def splash_html(
    title: str,
    message: str,
    logo_src: str | None = None,
    custom_html: str | None = None,
    *,
    logo_dark_src: str | None = None,
    light_colors: tuple[str, str] | None = None,
) -> str:
    """The splash shown until exlibris mounts: the project name, a logo and a status line.

    The splash takes its colors from exlibris's variables, so it follows the scheme in force.
    With ``logo_dark_src`` it holds both of the brand's logos and :data:`SPLASH_STYLE` shows the
    one for the scheme in force.

    ``custom_html`` (``ui.loading.custom-html``) is the author's own markup, inserted as
    written in place of the logo, title, spinner and message, as webrarian does. The container
    and an empty status line stay, so the observer still dismisses it and a bundle that fails
    to load still reports into it. What the author wrote was made for the light screen, so with
    ``light_colors`` (background, text; :func:`pyodidarian.brand.light_colors`) the container
    keeps them in every scheme."""
    if custom_html is not None:
        style = ""
        if light_colors is not None:
            background, text = (html.escape(c, quote=True) for c in light_colors)
            style = f' style="background: {background}; color: {text}; color-scheme: light;"'
        return (
            f'<div id="pyodidarian-loading" role="status" aria-live="polite"{style}>'
            f'{custom_html}<div id="pyodidarian-status"></div></div>'
        )
    if logo_src and logo_dark_src:
        logo = (
            f'<img class="pyodidarian-logo-light" src="{html.escape(logo_src)}" alt="">'
            f'<img class="pyodidarian-logo-dark" src="{html.escape(logo_dark_src)}" alt="">'
        )
    else:
        logo = f'<img src="{html.escape(logo_src)}" alt="">' if logo_src else ""
    return (
        '<div id="pyodidarian-loading" role="status" aria-live="polite">'
        f"{logo}"
        f'<div id="pyodidarian-title">{html.escape(title)}</div>'
        '<div class="pyodidarian-spinner" aria-hidden="true"></div>'
        f'<div id="pyodidarian-status">{html.escape(message)}</div>'
        "</div>"
    )


_SPLASH_SCRIPT = """<script>
(function () {
  var splash = document.getElementById("pyodidarian-loading");
  var root = document.getElementById("root");
  if (!splash || !root) return;
  var mounted = false, failed = false, obs = null;
  function dismiss() {
    if (mounted) return;
    mounted = true;
    if (obs) obs.disconnect();
    splash.removeAttribute("data-state");
    splash.classList.add("hidden");
  }
  function showError(message) {
    if (mounted) return;
    splash.setAttribute("data-state", "error");
    var spinner = splash.querySelector(".pyodidarian-spinner");
    if (spinner) spinner.style.display = "none";
    var status = document.getElementById("pyodidarian-status");
    if (!status) return;
    status.textContent = message + " ";
    var retry = document.createElement("button");
    retry.type = "button";
    retry.textContent = "Reload";
    retry.addEventListener("click", function () { location.reload(); });
    status.appendChild(retry);
  }
  if (root.childElementCount > 0) { dismiss(); return; }
  obs = new MutationObserver(function () { if (root.childElementCount > 0) dismiss(); });
  obs.observe(root, { childList: true });
  window.addEventListener("error", function (event) {
    var el = event.target;
    if (!mounted && el && el.tagName === "SCRIPT" && el.type === "module") {
      failed = true;
      obs.disconnect();
      var src = el.getAttribute("src") || "script";
      showError("The viewer (" + src + ") could not be loaded.");
    }
  }, true);
  setTimeout(function () {
    if (!mounted && !failed) {
      showError("The viewer is taking longer than expected to start. "
        + "Check your connection, or reload.");
    }
  }, @TIMEOUT_MS@);
})();
</script>"""


def splash_script(timeout_seconds: int = 60) -> str:
    """A classic inline script, placed before the module script, that hides the splash once
    exlibris mounts into ``#root``.

    If the bundle itself fails to load, the spinner becomes a message and a Reload button for
    good. After ``timeout_seconds`` without a mount the same message appears, but the observer
    keeps watching, so a bundle that arrives late on a slow connection still takes over."""
    return _SPLASH_SCRIPT.replace("@TIMEOUT_MS@", str(int(timeout_seconds) * 1000))
