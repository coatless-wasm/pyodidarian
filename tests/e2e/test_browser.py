"""Drive built sites in real browsers (pytest-playwright: Chromium, Firefox and WebKit).

Run with `uv run pytest -m browser --browser chromium` (and firefox, webkit) after
`uv run playwright install --with-deps chromium firefox webkit`. Needs the network: sites
are built from the Pyodide CDN, npm and PyPI.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
import urllib.parse
import zlib
from collections.abc import Iterator
from pathlib import Path

import pytest

from pyodidarian import (
    collection_example,
    collection_mirror,
    engine,
    serve,
    settings_set,
    viewer,
)
from pyodidarian.bind import bind
from pyodidarian.serve import reading_room
from tests.buildkit import make_project
from tests.e2e.static_host import StaticHost
from tests.sitekit import collection

pytestmark = pytest.mark.browser
BOOT_MS = 180_000
TERMINAL = "(document.querySelector('.xterm-rows') || document.body).innerText"


# Firefox's profile service opens <home>/Library/Application Support/Firefox/profiles.ini on
# startup, even when Playwright hands it a fresh -profile directory. On a Mac whose own
# Firefox keeps that folder out of the test process's reach ("Operation not permitted"),
# Playwright's Firefox exits with "Could not find profile folder." before opening a page.
# CoreFoundation takes the home directory from CFFIXED_USER_HOME, so a scratch home keeps it
# away from the user's own browser data. The folders Firefox creates there (Library,
# Documents, Downloads) get macOS's "everyone deny delete" ACL, dropped afterwards so pytest
# can remove them.
@pytest.fixture(scope="session")
def browser_type_launch_args(
    browser_type_launch_args: dict, browser_name: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict]:
    if browser_name != "firefox" or sys.platform != "darwin":
        yield browser_type_launch_args
        return
    home = tmp_path_factory.mktemp("firefox-home")
    yield {**browser_type_launch_args, "env": {**os.environ, "CFFIXED_USER_HOME": str(home)}}
    subprocess.run(["chmod", "-R", "-N", str(home)], check=False)


@pytest.fixture
def console_errors(page) -> list[str]:
    errors: list[str] = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: errors.append(str(err)))
    return errors


def boot(page, url: str) -> None:
    # Wide enough that no terminal line the tests look for wraps.
    page.set_viewport_size({"width": 2400, "height": 1200})
    page.goto(url)
    page.wait_for_selector(".cm-editor", timeout=BOOT_MS)
    page.wait_for_function("document.querySelector('.loading-overlay') === null", timeout=BOOT_MS)


def on_site(url: str, origin: str) -> bool:
    """A request to the site's own origin. WebKit's route interception also sees the
    `blob:<origin>/<id>` URL the Python worker starts from, which is the site's own."""
    return url.startswith((origin, "blob:" + origin))


def terminal(page) -> str:
    return page.evaluate(TERMINAL)


def wait_for_text(page, text: str, timeout: int = BOOT_MS) -> None:
    page.wait_for_function(f"t => {TERMINAL}.includes(t)", arg=text, timeout=timeout)


def share_url(base: str, items: list[dict], *, packages=(), run: bool = False) -> str:
    """A share link in exlibris's format (JSON items, zlib, base64: the `jz` flags)."""
    payload = base64.b64encode(zlib.compress(json.dumps(items).encode())).decode()
    query = []
    if packages:
        query.append("packages=" + ",".join(packages))
    if run:
        query.append("run=true")
    search = "?" + "&".join(query) if query else ""
    return f"{base}{search}#code={urllib.parse.quote(payload, safe='')}&jz"


@pytest.mark.parametrize("version", [v.version for v in engine.tested_versions()])
def test_boots_every_tested_pyodide(page, console_errors, tmp_path: Path, version: str) -> None:
    root = collection(
        tmp_path / "c",
        f"project:\n  name: boot\npyodide:\n  version: '{version}'\n"
        "files:\n  include: ['*.py']\nrepl:\n  auto-run: [hello.py]\n",
        {"hello.py": "import sys\nprint('BOOT-OK', sys.version.split()[0])\n"},
    )
    room = reading_room(root, block=False, open_browser=False)
    try:
        boot(page, room.url)
        wait_for_text(page, "BOOT-OK")
        assert page.evaluate("crossOriginIsolated") is True
        assert console_errors == []
    finally:
        room.close()


def test_the_splash_dismisses_once_mounted(page, console_errors, tmp_path: Path) -> None:
    # pyodidarian's own splash (#pyodidarian-loading, Task 4), not exlibris's .loading-overlay:
    # the inline observer in splash_script() hides it once something mounts into #root.
    root = collection(
        tmp_path / "c",
        "project:\n  name: splash\nfiles:\n  include: ['*.py']\nrepl:\n  auto-run: [hello.py]\n",
        {"hello.py": "print('SPLASH-OK')\n"},
    )
    room = reading_room(root, block=False, open_browser=False)
    try:
        boot(page, room.url)
        wait_for_text(page, "SPLASH-OK")
        splash = page.locator("#pyodidarian-loading")
        assert "hidden" in (splash.get_attribute("class") or "")
        assert not splash.is_visible()
        assert console_errors == []
    finally:
        room.close()


def test_a_dead_bundle_shows_reload(page, tmp_path: Path) -> None:
    # A module script that fails to load (Task 4): the spinner becomes a message and a Reload
    # button, read from #pyodidarian-status directly, not inferred from exlibris ever mounting.
    root = collection(
        tmp_path / "c",
        "project:\n  name: dead\nfiles:\n  include: ['*.py']\nrepl:\n  auto-run: [hello.py]\n",
        {"hello.py": "print('should not run')\n"},
    )
    bind(root)
    site = root / "_site"
    next(site.glob("exlibris-py.*.js")).unlink()  # the module script now 404s
    host = StaticHost(site)
    try:
        page.set_viewport_size({"width": 2400, "height": 1200})
        page.goto(host.url)
        page.wait_for_function(
            "() => document.getElementById('pyodidarian-status')"
            "?.textContent.includes('could not be loaded') ?? false",
            timeout=BOOT_MS,
        )
        splash = page.locator("#pyodidarian-loading")
        assert splash.get_attribute("data-state") == "error"
        assert "hidden" not in (splash.get_attribute("class") or "")
        reload_button = page.get_by_role("button", name="Reload")
        assert reload_button.count() == 1
        with page.expect_navigation(timeout=BOOT_MS):
            reload_button.click()
    finally:
        host.close()


def test_a_late_mount_still_replaces_the_timeout_message(page, tmp_path: Path, monkeypatch) -> None:
    # Shrinks splash_script's timeout (Task 4, default 60s) so the test does not wait a real
    # minute; the module script is delayed past it, so the timeout message must appear first.
    # The observer must still be watching afterwards ("the observer keeps watching"), so a
    # bundle that finally mounts still replaces it, read from #pyodidarian-loading directly.
    real_splash_script = viewer.splash_script
    monkeypatch.setattr(viewer, "splash_script", lambda: real_splash_script(2))
    root = collection(
        tmp_path / "c",
        "project:\n  name: late\nfiles:\n  include: ['*.py']\nrepl:\n  auto-run: [hello.py]\n",
        {"hello.py": "print('LATE-OK')\n"},
    )
    bind(root)
    host = StaticHost(root / "_site")

    def delay(route) -> None:
        time.sleep(3)  # past the 2s timeout, so the message shows before the late mount
        route.continue_()

    page.route("**/exlibris-py.*.js", delay)
    try:
        page.set_viewport_size({"width": 2400, "height": 1200})
        # wait_until="commit": the default ("load") does not fire until the deliberately
        # delayed module script has finished loading AND executing (a module script, like a
        # deferred one, blocks "load"), which is exactly the mount this test means to catch
        # happening late. Waiting only for the navigation to commit lets the assertions below
        # observe the timeout message before that mount, as the test's own comments intend.
        page.goto(host.url, wait_until="commit")
        page.wait_for_function(
            "() => document.getElementById('pyodidarian-status')"
            "?.textContent.includes('taking longer than expected') ?? false",
            timeout=10_000,
        )
        splash = page.locator("#pyodidarian-loading")
        assert "hidden" not in (splash.get_attribute("class") or "")
        page.wait_for_selector(".cm-editor", timeout=BOOT_MS)
        wait_for_text(page, "LATE-OK")
        assert "hidden" in (splash.get_attribute("class") or "")
    finally:
        host.close()


def test_an_online_site_installs_pinned_pypi_and_local_wheels(
    page, console_errors, tmp_path: Path
) -> None:
    root = tmp_path / "c"
    make_project(root / "greeter", "greeter", "0.1.0", requires=())
    collection(
        root,
        "project:\n  name: online\npackages:\n  requirements: [tabulate]\n"
        "  local: [./greeter]\nfiles:\n  include: ['*.py']\nrepl:\n  auto-run: [check.py]\n",
        {
            "check.py": "import tabulate, greeter\n"
            "print('ONLINE-OK', tabulate.__version__, greeter.VALUE)\n"
        },
    )
    bind(root)
    host = StaticHost(root / "_site", prefix="/repo/")
    try:
        boot(page, host.url)
        wait_for_text(page, "ONLINE-OK")
        assert any(r.startswith("/repo/wheels/") for r in host.requests)
        assert console_errors == []
    finally:
        host.close()


CHECK = """\
import numpy, tabulate, greeter
rows = open("/home/pyodide/data/my data #1 (été).csv").read().split()
print("OFFLINE-OK", numpy.__version__, tabulate.__version__, greeter.VALUE, len(rows))
"""
# A visitor's own micropip on an offline site (parent spec, "Offline sites and share links"):
# the site carries micropip although nothing asked for it (Task 10), exlibris gives it no index
# (P1 Task 7a), so it installs what the site carries and refuses anything else with its own
# "Can't fetch metadata" error, asking no one. The quoted arguments never match the printed
# lines, even when the terminal echoes the source.
CONSOLE = """\
import micropip
await micropip.install("tabulate")
print("MICROPIP", "installed", "tabulate")
try:
    await micropip.install("six")
except Exception as err:
    print("MICROPIP", "refused", err)
"""
# P1 Task 7a's OFFLINE_INSTALL_NOTE: the reason exlibris gives when it installs a package an
# offline site does not carry (a link's ?packages=, the Packages tab).
OFFLINE_INSTALL_NOTE = "this site is offline, so it can install only the packages it bundles"


def test_an_offline_site_under_a_sub_path_makes_no_request_to_another_origin(
    page, console_errors, tmp_path: Path
) -> None:
    root = tmp_path / "c"
    make_project(root / "greeter", "greeter", "0.1.0", requires=())
    collection(
        root,
        "project:\n  name: offline\npackages:\n  requirements: [numpy, tabulate]\n"
        "  local: [./greeter]\nfiles:\n  include: ['*.py', data/]\n"
        "repl:\n  auto-run: [check.py, console.py]\nbuild:\n  offline: true\n",
        {"check.py": CHECK, "console.py": CONSOLE, "data/my data #1 (été).csv": "x\n1\n2\n"},
    )
    bind(root)
    # A GitHub Pages project site: https://user.github.io/<repo>/.
    host = StaticHost(root / "_site", prefix="/course/week1/")
    origin = host.url.split("/course/")[0] + "/"
    elsewhere: list[str] = []

    def guard(route) -> None:
        if on_site(route.request.url, origin):
            route.continue_()
        else:
            elsewhere.append(route.request.url)
            route.abort()

    page.context.route("**/*", guard)
    try:
        boot(page, host.url)
        wait_for_text(page, "OFFLINE-OK")
        assert "OFFLINE-OK" in terminal(page) and " 1 3" in terminal(page)
        wait_for_text(page, "MICROPIP installed tabulate")  # a bundled package installs
        wait_for_text(page, "MICROPIP refused")  # six is not bundled
        assert "Can't fetch metadata for 'six'" in terminal(page)
        assert elsewhere == []
        assert console_errors == []
        # An open link asks for six, which this site does not carry (parent spec, "Offline
        # sites and share links"): a ✗ with its reason, never a request to another origin, and
        # the baked files still run, since the link carries no files. The failed install may
        # log to the console, so console errors are checked above, before the link.
        boot(page, host.url + "?packages=six")
        wait_for_text(page, "✗ six:")
        wait_for_text(page, OFFLINE_INSTALL_NOTE)
        wait_for_text(page, "OFFLINE-OK")
        assert elsewhere == []
    finally:
        host.close()


def test_a_mirror_installs_a_package_with_no_network(page, console_errors, tmp_path: Path) -> None:
    # collection_mirror() (Task 15) carries no files and no repl, so nothing in it can
    # auto-run: only a share link runs code inside one. This is the plan's own proof, flagged
    # missing by the Task 15 fix round, that a visitor's own micropip.install() works against
    # a mirror's static simple/<name>/index.html with no request to another origin.
    result = collection_mirror(tmp_path / "m", packages=["tabulate"], share_links="open")
    host = StaticHost(result.output)
    elsewhere: list[str] = []

    def guard(route) -> None:
        if on_site(route.request.url, host.url):
            route.continue_()
        else:
            elsewhere.append(route.request.url)
            route.abort()

    page.context.route("**/*", guard)
    link = share_url(
        host.url,
        [
            {
                "name": "check.py",
                "text": 'import micropip\nawait micropip.install("tabulate")\n'
                'import tabulate\nprint("MIRROR-OK", tabulate.__version__)\n',
            }
        ],
        run=True,
    )
    try:
        boot(page, link)
        wait_for_text(page, "MIRROR-OK")
        assert elsewhere == []
        assert console_errors == []
    finally:
        host.close()


CROSS_CHECK = (
    "import micropip\n"
    "try:\n"
    '    await micropip.install("tabulate")\n'
    "    import tabulate\n"
    '    print("CROSS-OK", tabulate.__version__)\n'
    "except Exception as err:\n"
    '    print("CROSS-FAILED", type(err).__name__)\n'
)


@pytest.mark.parametrize("lost", ["once", "always"])
def test_an_engine_file_that_fails_is_asked_for_again_and_then_named(
    page, tmp_path: Path, lost: str
) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: lab\nfiles:\n  include: ['*.py']\nbuild:\n  offline: true\n",
        {"hello.py": "print('hello')\n"},
    )
    bind(root)
    host = StaticHost(root / "_site")
    asked = []

    def answer(route) -> None:
        asked.append(route.request.url)
        if lost == "always" or len(asked) == 1:
            route.abort()
        else:
            route.continue_()

    page.context.route("**/pyodide.asm.wasm", answer)
    try:
        page.goto(host.url)
        settled = ".boot-error-detail" if lost == "always" else ".repl:not(:has(.loading-overlay))"
        page.wait_for_selector(settled, timeout=30_000)
        assert len(asked) == (3 if lost == "always" else 2)
        if lost == "always":
            detail = page.locator(".boot-error-detail").inner_text()
            assert detail.startswith("Could not download pyodide.asm.wasm: ")
    finally:
        host.close()


def test_an_offline_site_works_on_a_rooms_own_network(page, tmp_path: Path) -> None:
    # A classroom's server is usually plain http, where the browser has no crypto.randomUUID and
    # no crypto.subtle. 127.0.0.1 counts as secure, so the site gets a name of its own here.
    root = collection(
        tmp_path / "c",
        "project:\n  name: lab\nfiles:\n  include: ['*.py']\nrepl:\n  auto-run: [hello.py]\n"
        "build:\n  offline: true\n",
        {"hello.py": "print('LAB-OK')\n"},
    )
    bind(root)
    host = StaticHost(root / "_site")
    lab, outside = "http://lab-server.test/", []

    def answer(route) -> None:
        url = route.request.url
        if url.startswith(lab):
            route.fulfill(response=route.fetch(url=host.url + url.removeprefix(lab)))
        elif on_site(url, lab):
            route.continue_()
        else:
            outside.append(url)
            route.abort()

    page.context.route("**/*", answer)
    try:
        boot(page, lab)
        assert page.evaluate("isSecureContext") is False
        wait_for_text(page, "LAB-OK")
        page.locator(".cm-content").click()
        page.keyboard.type("# mine")
        page.wait_for_timeout(2_000)  # past the delay before an edit is stored
        assert "could not be kept" not in terminal(page)
        page.reload()
        page.wait_for_selector(".cm-editor", timeout=BOOT_MS)
        page.wait_for_function(
            "document.querySelector('.cm-content').innerText.includes('# mine')", timeout=BOOT_MS
        )
        assert outside == []
    finally:
        host.close()


@pytest.mark.parametrize("allow_origin", [True, False], ids=["open", "closed"])
def test_a_site_installs_from_a_mirror_on_another_origin(
    page, tmp_path: Path, allow_origin: bool
) -> None:
    # A mirror's _headers opens its index and wheels to other origins (as webrarian's /repo/*
    # rule does), so a site that lists the mirror in packages.index-urls installs from it.
    # PyPI answers 404, as a proxy that refuses it would, and micropip tries the next index:
    # the mirror.
    mirror = collection_mirror(tmp_path / "m", packages=["tabulate"]).output
    if not allow_origin:
        rules = (mirror / "_headers").read_text(encoding="utf-8")
        (mirror / "_headers").write_text(
            rules.replace("  Access-Control-Allow-Origin: *\n", ""), encoding="utf-8"
        )
    mirror_host = StaticHost(mirror)
    root = collection(
        tmp_path / "c",
        f"project:\n  name: c\npackages:\n  index-urls: ['{mirror_host.url}simple/']\n",
    )
    bind(root)
    site_host = StaticHost(root / "_site")
    refused: list[str] = []

    def guard(route) -> None:
        if urllib.parse.urlsplit(route.request.url).hostname in PYPI_HOSTS:
            refused.append(route.request.url)
            route.fulfill(
                status=404, body="Not Found", headers={"Access-Control-Allow-Origin": "*"}
            )
        else:
            route.continue_()

    page.context.route("**/*", guard)
    link = share_url(site_host.url, [{"name": "check.py", "text": CROSS_CHECK}], run=True)
    index_page = mirror_host.url + "simple/tabulate/"
    try:
        if allow_origin:
            boot(page, link)
            wait_for_text(page, "CROSS-OK")
            assert any(r.endswith(".whl") for r in mirror_host.requests)
        else:
            # The mirror answers, but without the header the browser keeps the page from
            # reading it.
            with page.expect_event("requestfailed", lambda r: r.url == index_page, timeout=BOOT_MS):
                boot(page, link)
            # And micropip.install() raises. In WebKit it never returned before exlibris
            # 0.1.4: a failed fetch there rejects with an error that has no stack, which
            # Pyodide does not take for an error.
            wait_for_text(page, "CROSS-FAILED")
        assert refused, "micropip did not try PyPI first"
        # micropip asked for "<index>/tabulate/": the trailing slash of index-urls is gone.
        assert "/simple/tabulate/" in mirror_host.requests
    finally:
        site_host.close()
        mirror_host.close()


PYPI_HOSTS = ("pypi.org", "files.pythonhosted.org")


def test_the_demo_opens_with_results_on_a_host_without_headers(
    page, console_errors, tmp_path: Path
) -> None:
    # The docs site publishes this example at demo/ on GitHub Pages, which sends no headers of
    # the site's own, so the page is not cross-origin isolated. A visitor sees the tables and
    # the chart without pressing Run.
    root = collection_example("data-analysis", tmp_path / "demo")
    site = bind(root).output
    (site / "_headers").unlink()
    host = StaticHost(site, "/pyodidarian/demo/")
    try:
        boot(page, host.url)
        wait_for_text(page, "18140")  # North's revenue, from the first script
        page.wait_for_selector('img[alt="Figure output"], .plot img', timeout=BOOT_MS)
        assert page.evaluate("crossOriginIsolated") is False
        assert console_errors == []
    finally:
        host.close()


def test_run_all_runs_the_basic_example(page, tmp_path: Path) -> None:
    host = StaticHost(bind(collection_example("basic", tmp_path / "basic")).output)
    try:
        boot(page, host.url)
        page.get_by_role("button", name="Run All").click()
        wait_for_text(page, "Hello from Python 3")
    finally:
        host.close()


FIGURE = (
    "import plotly.graph_objects as go\n"
    "fig = go.Figure(go.Bar(x=[1, 2], y=[3, 4]))\nprint('FIGURE-READY')\nfig\n"
)


def figure_drawn(page) -> None:
    """Wait until plotly has drawn inside exlibris's sandboxed figure frame (``srcdoc``)."""
    page.wait_for_function("() => document.querySelectorAll('iframe').length > 0", timeout=BOOT_MS)
    for _ in range(600):
        frames = [f for f in page.frames if f.url == "about:srcdoc"]
        if frames and frames[0].evaluate(
            "() => document.querySelectorAll('.js-plotly-plot .main-svg').length > 0"
        ):
            return
        page.wait_for_timeout(100)
    raise AssertionError("no plotly figure was drawn in the figure frame")


def plots_collection(tmp_path: Path, *, offline: bool) -> Path:
    return collection(
        tmp_path / "c",
        "project:\n  name: plots\npackages:\n  requirements: [plotly]\n"
        "files:\n  include: ['*.py']\nrepl:\n  auto-run: [fig.py]\n"
        f"build:\n  offline: {str(offline).lower()}\n",
        {"fig.py": FIGURE},
    )


def test_online_plotly_figures_render(page, console_errors, tmp_path: Path) -> None:
    # Online, the figure frame loads plotly.js from the CDN exlibris names, under the page's
    # COEP require-corp: this pins that the response may be embedded there (the parent spec's
    # "Plotly under COEP": a CORS-enabled CDN with crossorigin="anonymous", from P2 on).
    room = reading_room(plots_collection(tmp_path, offline=False), block=False, open_browser=False)
    try:
        boot(page, room.url)
        wait_for_text(page, "FIGURE-READY")
        figure_drawn(page)
        assert console_errors == []
    finally:
        room.close()


def test_offline_plotly_figures_need_no_cdn(page, console_errors, tmp_path: Path) -> None:
    # The frame is sandboxed (an opaque origin), so the site's own plotly.js is another
    # origin's script to it: without CORP cross-origin (Task 6) COEP blocks it.
    root = plots_collection(tmp_path, offline=True)
    bind(root)
    host = StaticHost(root / "_site")
    elsewhere: list[str] = []

    def guard(route) -> None:
        if on_site(route.request.url, host.url):
            route.continue_()
        else:
            elsewhere.append(route.request.url)
            route.abort()

    page.context.route("**/*", guard)
    try:
        boot(page, host.url)
        wait_for_text(page, "FIGURE-READY")
        figure_drawn(page)
        assert any(r.startswith("/plotly.") for r in host.requests)
        assert elsewhere == []
        assert console_errors == []
    finally:
        host.close()


# The link's ?packages= names tabulate: it is not in the Pyodide distribution, so only the
# link can install it. (exlibris-py loads distribution packages a block imports by itself,
# `loadPackagesFromImports` in its eval console, so a distribution package such as six would
# import in every mode and could not show whether the link's packages were used.) The script
# prints what it found, so no test depends on how exlibris reports an install; its quoted
# arguments never match the printed line, even when the terminal echoes the source.
# Which copy of the startup script ran is read from the global it sets, printed by a file that
# runs after it: exlibris runs the startup script without writing its output to the terminal
# (Shell.tsx at the vendored commit), and no spec says it does. Its quoted arguments never match
# the printed line, even when the terminal echoes the source.
STARTUP_SEEN = 'print("STARTUP", globals().get("STARTED_BY", "never-ran"))\n'

SHARED_SCRIPT = (
    STARTUP_SEEN
    + """\
try:
    import tabulate
except ImportError:
    print("SHARED", "without-the-link-package")
else:
    print("SHARED", "with", tabulate.__name__)
"""
)


@pytest.mark.parametrize("mode", ["open", "fixed", "off"])
def test_share_links_follow_the_sites_mode(page, console_errors, tmp_path: Path, mode: str) -> None:
    # `off` is written bare, as a user would: pyodidarian reads YAML's false back as "off".
    root = collection(
        tmp_path / "c",
        f"project:\n  name: share\nfiles:\n  include: ['*.py']\n"
        f"repl:\n  startup-script: setup.py\n  auto-run: [hello.py]\n  share-links: {mode}\n",
        {
            "hello.py": STARTUP_SEEN + "print('BAKED')\n",
            "setup.py": 'STARTED_BY = "from-the-site"\n',
        },
    )
    room = reading_room(root, block=False, open_browser=False)
    link = share_url(
        room.url,
        [
            {"name": "hello.py", "text": SHARED_SCRIPT},
            # A link file at the startup script's path (parent spec, 2026-09-25): the startup
            # script is part of the environment, so the site's own copy always runs, and the
            # link's is added as setup-shared.py in every mode that accepts links.
            {"name": "setup.py", "text": 'STARTED_BY = "from-the-link"\n'},
        ],
        packages=["tabulate"],
        run=True,
    )
    try:
        boot(page, link)
        share = page.locator('[title="Share code"]')
        if mode == "open":
            wait_for_text(page, "SHARED with tabulate")
            text = terminal(page)
            assert "BAKED" not in text
            assert "STARTUP from-the-site" in text and "setup-shared.py" in text
            assert share.count() == 1
        elif mode == "fixed":
            wait_for_text(page, "SHARED without-the-link-package")  # the packages were ignored
            text = terminal(page)  # the link's autorun flag was kept: its files ran
            assert "was added as hello-shared.py" in text
            assert "carry files only" in text
            assert "BAKED" not in text
            assert "STARTUP from-the-site" in text and "setup-shared.py" in text
            assert share.count() == 1
        else:
            wait_for_text(page, "BAKED")
            text = terminal(page)
            assert text.count("does not accept share links") == 1  # one notice
            assert "SHARED" not in text and "setup-shared.py" not in text
            assert "STARTUP from-the-site" in text
            assert share.count() == 0
        assert console_errors == []
    finally:
        room.close()


BG = "getComputedStyle(document.documentElement).getPropertyValue('--bg-primary').trim()"
ACCENT = "getComputedStyle(document.documentElement).getPropertyValue('--accent-color').trim()"
EDITOR_BG = "getComputedStyle(document.querySelector('.cm-editor')).backgroundColor"


def test_a_light_brand_stays_out_of_dark_mode(page, tmp_path: Path) -> None:
    # P1's theming contract: in dark mode exlibris's own text and syntax colors are for a dark
    # background, so the branded example's parchment applies only in light mode.
    root = collection_example("branded", tmp_path / "branded")
    bind(root)
    host = StaticHost(root / "_site")
    try:
        page.emulate_media(color_scheme="light")
        boot(page, host.url)
        assert page.evaluate(BG).lower() == "#f8f1e0"
        page.emulate_media(color_scheme="dark")
        assert page.evaluate(BG).lower() not in ("", "#f8f1e0")
        assert page.evaluate(EDITOR_BG) != "rgb(248, 241, 224)"
        assert page.evaluate(ACCENT).lower() == "#b84130"  # the accent applies in both
    finally:
        host.close()


def test_a_font_host_that_never_answers_does_not_hold_the_page_back(page, tmp_path: Path) -> None:
    # A firewall that drops the request leaves it open for minutes. Python must start anyway,
    # in the fallback font, and the brand's font applies once its stylesheet arrives.
    host = StaticHost(bind(collection_example("branded", tmp_path / "branded")).output)
    arrived = {
        "headers": {"content-type": "text/css", "access-control-allow-origin": "*"},
        "body": ":root { --font-arrived: yes }",
    }
    held: list = []

    def hold_the_first(route) -> None:
        # WebKit asks again when the stylesheet is switched on; a real host's is in its cache.
        if held:
            route.fulfill(**arrived)
        else:
            held.append(route)

    page.route("https://fonts.googleapis.com/**", hold_the_first)
    try:
        page.goto(host.url, wait_until="domcontentloaded", timeout=30_000)
        wait_for_text(page, "19 mpg")
        held[0].fulfill(**arrived)
        page.wait_for_function(
            "getComputedStyle(document.documentElement).getPropertyValue('--font-arrived') !== ''"
        )
    finally:
        host.close()


GEAR = 'button[aria-label="Settings"]'
THEME_KEY = '"exlibris-theme:" + location.origin + "/"'


def test_a_visitors_stored_choice_beats_the_system(page, tmp_path: Path) -> None:
    # exlibris keeps a choice from its Settings gear under exlibris-theme:<origin><path>; the
    # page reads it before the splash is drawn, and the brand's light palette follows it.
    # The system scheme is set after the page loads: Playwright's Firefox ignores a
    # color_scheme emulated before the first navigation.
    root = collection_example("branded", tmp_path / "branded")
    bind(root)
    host = StaticHost(root / "_site")
    try:
        boot(page, host.url)
        page.emulate_media(color_scheme="dark")
        assert page.locator(GEAR).count() == 1
        assert page.evaluate(BG).lower() not in ("", "#f8f1e0")
        page.evaluate(f"localStorage.setItem({THEME_KEY}, 'light')")
        boot(page, host.url)
        page.emulate_media(color_scheme="dark")
        assert page.evaluate("document.documentElement.dataset.theme") == "light"
        assert page.evaluate(BG).lower() == "#f8f1e0"
    finally:
        host.close()


def test_a_pinned_site_has_no_gear_and_ignores_the_system(page, tmp_path: Path) -> None:
    root = collection_example("branded", tmp_path / "branded")
    settings_set(root, {"ui.theme": "dark"})
    bind(root)
    host = StaticHost(root / "_site")
    try:
        boot(page, host.url)
        page.emulate_media(color_scheme="light")
        assert page.evaluate("document.documentElement.dataset.theme") == "dark"
        assert page.locator(GEAR).count() == 0
        # Pinned dark, the light palette stays out even on a light system.
        assert page.evaluate(BG).lower() not in ("", "#f8f1e0")
    finally:
        host.close()


REDEPLOY = (
    "project:\n  name: redeploy\npackages:\n  requirements: [{reqs}]\n"
    "files:\n  include: ['*.py']\nrepl:\n  auto-run: [app.py]\n"
    "build:\n  offline: true\n  service-worker: {sw}\n"
)


@pytest.mark.parametrize("service_worker", [False, True], ids=["headers", "service-worker"])
def test_a_redeploy_is_never_served_stale(page, tmp_path: Path, service_worker: bool) -> None:
    # M36: a returning visitor must get the new package set, not a cached site lock.
    sw = "true" if service_worker else "false"
    root = collection(
        tmp_path / "c",
        REDEPLOY.format(reqs="numpy", sw=sw),
        {"app.py": "import numpy\nprint('VERSION-1')\n"},
    )
    bind(root)
    host = StaticHost(root / "_site")
    try:
        boot(page, host.url)
        wait_for_text(page, "VERSION-1")
        if service_worker:
            page.wait_for_function(
                "navigator.serviceWorker.getRegistrations().then(r => r.length > 0)",
                timeout=BOOT_MS,
            )
            boot(page, host.url)  # a second visit, now through the worker
            wait_for_text(page, "VERSION-1")
        (root / "_pyodidarian.yml").write_text(
            REDEPLOY.format(reqs="numpy, tabulate", sw=sw), encoding="utf-8"
        )
        (root / "app.py").write_text(
            "import tabulate\nprint('VERSION-2', tabulate.__version__)\n", encoding="utf-8"
        )
        bind(root)
        boot(page, host.url)
        wait_for_text(page, "VERSION-2")
        assert "ModuleNotFoundError" not in terminal(page)
    finally:
        host.close()


def test_turning_the_service_worker_off_retires_it(page, tmp_path: Path) -> None:
    config = "project:\n  name: sw\nbuild:\n  service-worker: {}\n"
    root = collection(tmp_path / "c", config.format("true"))
    bind(root)
    host = StaticHost(root / "_site")
    try:
        boot(page, host.url)
        page.wait_for_function(
            "navigator.serviceWorker.getRegistrations().then(r => r.length > 0)", timeout=BOOT_MS
        )
        (root / "_pyodidarian.yml").write_text(config.format("false"), encoding="utf-8")
        bind(root)
        assert (
            (root / "_site/sw.js")
            .read_text(encoding="utf-8")
            .startswith("// pyodidarian-sw (retired)")
        )
        page.goto(host.url)
        page.wait_for_function(
            "navigator.serviceWorker.getRegistrations().then(r => r.length === 0)",
            timeout=60_000,
        )
    finally:
        host.close()


def test_watch_mode_reloads_after_an_edit(page, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(serve, "WATCH_INTERVAL", 0.2)
    root = collection(
        tmp_path / "c",
        "project:\n  name: watch\nfiles:\n  include: ['*.py']\nrepl:\n  auto-run: [app.py]\n",
        {"app.py": "print('EDIT-ONE')\n"},
    )
    room = reading_room(root, watch=True, block=False, open_browser=False)
    try:
        boot(page, room.url)
        wait_for_text(page, "EDIT-ONE")
        with page.expect_navigation(timeout=60_000):
            (root / "app.py").write_text("print('EDIT-TWO')\n", encoding="utf-8")
        page.wait_for_selector(".cm-editor", timeout=BOOT_MS)
        wait_for_text(page, "EDIT-TWO")
    finally:
        room.close()
