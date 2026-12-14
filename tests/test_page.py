import re
from pathlib import Path
from urllib.parse import unquote

import pytest

from pyodidarian import viewer
from pyodidarian.errors import BuildError


def test_host_template_has_every_slot_once() -> None:
    template = viewer.host_template()
    for marker in (viewer.HEAD, viewer.AFTER_CSS, viewer.SPLASH, viewer.SCRIPTS, viewer.TITLE):
        assert template.count(marker) == 1, marker
    assert '<script type="module" src="./exlibris-py.js"></script>' in template


def test_render_page_fills_every_slot_literally() -> None:
    title = r"Regex drills: \d+ and \1 in C:\data $1"
    page = viewer.Page(
        title=title,
        head=("<meta name=a>",),
        after_css=("<style>:root{}</style>",),
        splash="<div id=s></div>",
        scripts=("<script>1</script>",),
        css_href="./exlibris-py.0123abcd.css",
        js_src="./exlibris-py.89abcdef.js",
    )
    out = viewer.render_page(page)
    assert f"<title>{title}</title>" in out
    assert '<link rel="stylesheet" href="./exlibris-py.0123abcd.css">' in out
    assert '<script type="module" src="./exlibris-py.89abcdef.js"></script>' in out
    assert "pyodidarian:" not in out
    # The head comes before the bundle's stylesheet; the brand's rule and the splash script
    # come after it, and the splash script before the module script.
    assert out.index("<meta name=a>") < out.index("exlibris-py.0123abcd.css")
    assert out.index("exlibris-py.0123abcd.css") < out.index("<style>:root{}</style>")
    assert out.index("<script>1</script>") < out.index("exlibris-py.89abcdef.js")


def test_render_page_escapes_the_title() -> None:
    out = viewer.render_page(viewer.Page(title="</title><script>alert(1)</script>"))
    assert "<script>alert(1)</script>" not in out
    assert "<title>&lt;/title&gt;&lt;script&gt;" in out


def test_render_page_refuses_a_broken_template() -> None:
    with pytest.raises(BuildError, match="exactly one"):
        viewer.render_page(viewer.Page(title="x"), template="<html></html>")


def test_meta_tags_escape_attributes() -> None:
    tags = viewer.meta_tags(
        description='He said "hi" & <left>',
        title="T",
        og_image="https://example.org/a.png",
        og_type='article" x="y',
        twitter_card="summary_large_image",
    )
    assert '<meta name="description" content="He said &quot;hi&quot; &amp; &lt;left&gt;">' in tags
    assert '<meta property="og:image" content="https://example.org/a.png">' in tags
    assert '<meta property="og:type" content="article&quot; x=&quot;y">' in tags
    assert '<meta name="twitter:card" content="summary_large_image">' in tags
    # ui.meta.og-type defaults to website, as in webrarian.
    assert '<meta property="og:type" content="website">' in viewer.meta_tags(
        description=None, title="T"
    )


def test_splash_escapes_text_and_the_script_waits_for_root() -> None:
    splash = viewer.splash_html("<b>x</b>", "Loading Python…", logo_src='a".png')
    assert "&lt;b&gt;x&lt;/b&gt;" in splash and 'src="a&quot;.png"' in splash
    script = viewer.splash_script(45)
    assert "45000" in script and "MutationObserver" in script and "Reload" in script
    assert re.search(r"<script>\n\(function", script)


def test_custom_loading_html_replaces_the_splash_contents() -> None:
    # ui.loading.custom-html is the author's own markup, as in webrarian. It stays inside the
    # container the observer dismisses, above the status line a dead bundle reports into.
    custom = '<div class="my-loader"><h3>Loading the lab</h3></div>'
    splash = viewer.splash_html("Lab", "Loading Python…", logo_src="logo.svg", custom_html=custom)
    assert splash == (
        '<div id="pyodidarian-loading" role="status" aria-live="polite">'
        f'{custom}<div id="pyodidarian-status"></div></div>'
    )


def test_the_default_favicon_is_pyodidarians_own_icon() -> None:
    # Inline, so a site without a favicon of its own neither asks for /favicon.ico nor carries
    # another file. The docs site shows the same drawing.
    start, end = '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,', '">'
    assert viewer.DEFAULT_FAVICON.startswith(start) and viewer.DEFAULT_FAVICON.endswith(end)
    encoded = viewer.DEFAULT_FAVICON.removeprefix(start).removesuffix(end)
    assert not set(encoded) & set('"<>#\n')
    icon = Path(__file__).parents[1] / "docs/images/favicon.svg"
    assert unquote(encoded) == icon.read_text(encoding="utf-8").strip()
    assert len(encoded) < 4096


def test_a_pinned_page_carries_its_scheme_on_html() -> None:
    # The loading screen is drawn in the pinned scheme before any script runs.
    auto = viewer.render_page(viewer.Page(title="t"))
    assert '<html lang="en">' in auto and "data-theme" not in auto.split("<head>")[0]
    dark = viewer.render_page(viewer.Page(title="t", theme="dark"))
    assert '<html lang="en" data-theme="dark">' in dark
    with pytest.raises(ValueError, match="theme"):
        viewer.render_page(viewer.Page(title="t", theme='dark" onload="x'))


def test_the_theme_script_applies_a_visitors_stored_choice() -> None:
    # exlibris keeps the choice under exlibris-theme:<origin><path> (ARCHITECTURE.md,
    # "Theming contract"), the key webrarian's page reads too. A pinned page is left alone.
    script = viewer.THEME_SCRIPT
    assert script.startswith("<script>(function () {") and script.endswith("</script>")
    assert '"exlibris-theme:" + location.origin + ' in script
    assert 'location.pathname.replace(/\\/index\\.html$/, "/")' in script
    assert 'if (!root.hasAttribute("data-theme"))' in script
    assert "catch (e)" in script


def test_custom_loading_html_keeps_its_light_colors() -> None:
    # What the author wrote was made for the light screen, as in webrarian.
    splash = viewer.splash_html(
        "Lab", "Loading Python…", custom_html="<p>hi</p>", light_colors=("#F8F1E0", "#62291F")
    )
    assert splash.startswith(
        '<div id="pyodidarian-loading" role="status" aria-live="polite" '
        'style="background: #F8F1E0; color: #62291F; color-scheme: light;">'
    )


def test_the_splash_shows_each_logo_in_its_scheme() -> None:
    splash = viewer.splash_html(
        "Lab",
        "Loading Python…",
        logo_src="assets/brand/logo.svg",
        logo_dark_src="assets/brand/logo-dark.svg",
    )
    assert (
        '<img class="pyodidarian-logo-light" src="assets/brand/logo.svg" alt="">'
        '<img class="pyodidarian-logo-dark" src="assets/brand/logo-dark.svg" alt="">'
    ) in splash
    style = viewer.SPLASH_STYLE
    assert ".pyodidarian-logo-dark { display: none; }" in style
    assert (
        ':where(:root:not([data-theme="light"])) .pyodidarian-logo-dark { display: block; }'
        in style
    )
    assert ':where(:root[data-theme="dark"]) .pyodidarian-logo-light { display: none; }' in style
    # One logo is the same <img> as before.
    assert '<img src="logo.svg" alt="">' in viewer.splash_html("Lab", "m", logo_src="logo.svg")
