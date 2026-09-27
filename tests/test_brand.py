from pathlib import Path

import pytest

from pyodidarian import brand
from pyodidarian.config import CONFIG_NAME, load_config
from pyodidarian.errors import ConfigError


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "proj"
    r.mkdir()
    (r / CONFIG_NAME).write_text("project:\n  name: proj\n", encoding="utf-8")
    return r


def test_shorthands_are_expanded() -> None:
    data = brand.normalize_brand(
        {
            "logo": "logo.svg",
            "typography": {"base": "Inter", "monospace": {"family": "Fira Code"}},
            "meta": {"name": {"full": "Fuel Economy Lab", "short": "FEL"}},
            "color": {"palette": {"brick": "#B84130"}, "primary": "brick", "background": "white"},
        }
    )
    assert data["logo"] == {"small": "logo.svg", "medium": "logo.svg", "large": "logo.svg"}
    assert data["typography"]["base"] == {"family": "Inter"}
    assert data["meta"]["name"] == "Fuel Economy Lab"
    assert data["color"]["primary"] == "#B84130"
    assert data["color"]["background"] == "white"  # not a palette name: a CSS keyword


def test_brand_comes_from_the_default_file_a_path_or_inline(root: Path) -> None:
    assert brand.load_brand(load_config(root)) is None
    (root / "_brand.yml").write_text("color:\n  primary: '#123456'\n", encoding="utf-8")
    assert brand.load_brand(load_config(root)).get("color", "primary") == "#123456"
    (root / "theme").mkdir()
    (root / "theme" / "b.yml").write_text("logo: logo.png\n", encoding="utf-8")
    (root / CONFIG_NAME).write_text("project:\n  name: p\nbrand: theme/b.yml\n", encoding="utf-8")
    loaded = brand.load_brand(load_config(root))
    assert loaded.base == root / "theme" and loaded.source == "theme/b.yml"
    (root / CONFIG_NAME).write_text(
        "project:\n  name: p\nbrand:\n  color:\n    primary: navy\n", encoding="utf-8"
    )
    assert brand.load_brand(load_config(root)).get("color", "primary") == "navy"


def test_a_missing_brand_file_is_an_error(root: Path) -> None:
    (root / CONFIG_NAME).write_text("project:\n  name: p\nbrand: nope.yml\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="`brand` names nope.yml, which does not exist"):
        brand.load_brand(load_config(root))


@pytest.mark.parametrize(
    "value", ["#abc", "#B84130", "#b84130cc", "rgb(74, 144, 217)", "hsl(10 50% 40% / 0.5)", "navy"]
)
def test_css_colours_that_pass(value: str) -> None:
    assert brand.css_color(value, "f") == value


@pytest.mark.parametrize(
    "value", ["red;}</style><script>alert(1)</script>", "url(x)", "#12", "var(--x)", 12]
)
def test_css_colours_that_are_dropped(value, capsys) -> None:
    assert brand.css_color(value, "brand.color.primary") is None
    assert "is not a CSS colour" in capsys.readouterr().err


def test_font_family_and_site_url_validation(capsys) -> None:
    assert brand.css_font_family("Fira Code", "f") == "Fira Code"
    assert brand.css_font_family('x"; } body { display:none', "f") is None
    assert brand.site_url("https://user.github.io/repo/") == "https://user.github.io/repo"
    assert brand.site_url("javascript:alert(1)") is None
    err = capsys.readouterr().err
    assert "is not a font family name" in err and "is not an http(s) URL" in err


def test_hex_mixing() -> None:
    assert brand.hex_rgb("#fff") == (255, 255, 255)
    assert brand.hex_rgb("#B84130cc") == (184, 65, 48)
    assert brand.hex_rgb("navy") is None
    assert brand.mix((255, 255, 255), (0, 0, 0), 0.92) == "#ebebeb"


def test_css_variables_cover_the_core_contract() -> None:
    b = brand.Brand(
        brand.normalize_brand(
            {
                "color": {"primary": "#4A90D9", "background": "#1a1a2e", "foreground": "#e0e0e0"},
                "typography": {"base": "Inter", "monospace": "Fira Code"},
            }
        ),
        Path("."),
        "t",
    )
    v = brand.css_variables(b)
    assert v["--accent-color"] == "#4A90D9"
    assert v["--bg-primary"] == "#1a1a2e"
    assert v["--text-primary"] == "#e0e0e0"
    assert v["--bg-secondary"] == "#2a2a3c"  # 92% background, 8% text: never exlibris's #f5f5f5
    assert v["--font-body"] == '"Inter", system-ui, sans-serif'
    assert v["--font-mono"] == '"Fira Code", ui-monospace, monospace'
    rule = brand.root_rule(v)
    assert rule.startswith("<style>:root { --accent-color: #4A90D9; --bg-primary: #1a1a2e;")
    assert "@media" not in rule  # a dark palette applies in both colour schemes


def test_non_hex_colours_are_mixed_by_the_browser() -> None:
    b = brand.Brand({"color": {"primary": "teal", "background": "navy"}}, Path("."), "t")
    v = brand.css_variables(b)
    assert v["--bg-secondary"] == "color-mix(in srgb, var(--bg-primary) 92%, var(--text-primary))"
    assert v["--accent-hover"] == "color-mix(in srgb, var(--accent-color) 85%, black)"


PARCHMENT = {
    "palette": {"brick": "#B84130", "umber": "#62291F", "parchment": "#F8F1E0"},
    "primary": "brick",
    "background": "parchment",
    "foreground": "umber",
}


def rule_for(color: dict) -> str:
    b = brand.Brand(brand.normalize_brand({"color": color}), Path("."), "t")
    return brand.root_rule(brand.css_variables(b))


def test_a_light_palette_is_scoped_to_light_mode() -> None:
    # P1's theming contract: in dark mode exlibris switches every default a producer leaves
    # unset to its dark palette and keeps oneDark's syntax colours, so a light palette must
    # not reach dark-mode visitors. The accent applies in both schemes.
    assert rule_for(PARCHMENT) == (
        "<style>:root { --accent-color: #B84130; --accent-hover: #9c3729; } "
        "@media (prefers-color-scheme: light) { :root { --bg-primary: #F8F1E0; "
        "--text-primary: #62291F; --bg-secondary: #ece1d1; --bg-tertiary: #e0d1c1; "
        "--border-color: #ceb9aa; --text-secondary: #8f6559; } }</style>"
    )


def test_a_background_without_a_foreground_is_scoped_to_light_mode() -> None:
    # In dark mode exlibris's #e0e0e0 text would land on this background (P1's themeNotes),
    # whether the background is light or dark.
    for background in ("#F8F1E0", "#1a1a2e"):
        rule = rule_for({"background": background})
        assert rule.startswith(
            "<style>@media (prefers-color-scheme: light) { :root { "
            f"--bg-primary: {background}; --bg-secondary: color-mix("
        )
        assert rule.count(":root") == 1


def test_a_dark_palette_applies_in_both_schemes() -> None:
    rule = rule_for({"primary": "#4A90D9", "background": "#1a1a2e", "foreground": "#e0e0e0"})
    assert rule.startswith("<style>:root { ") and "@media" not in rule
    for name in (
        "--bg-primary",
        "--bg-secondary",
        "--bg-tertiary",
        "--text-primary",
        "--text-secondary",
        "--border-color",
    ):
        assert f"{name}: " in rule, name
    # A background that is not a hex colour counts as light.
    light = rule_for({"background": "navy", "foreground": "white"})
    assert "@media (prefers-color-scheme: light) { :root { --bg-primary: navy;" in light
    assert brand.relative_luminance((255, 255, 255)) == pytest.approx(1.0)
    assert brand.relative_luminance((0, 0, 0)) == 0.0


def test_no_brand_means_no_rule() -> None:
    assert brand.css_variables(None) == {}
    assert brand.root_rule({}) == ""


def test_apply_brand_copies_assets_and_links_them(tmp_path: Path) -> None:
    base = tmp_path / "b"
    (base / "fonts").mkdir(parents=True)
    (base / "logo.svg").write_text("<svg/>", encoding="utf-8")
    (base / "fonts" / "Mono-Regular.woff2").write_bytes(b"font")
    data = brand.normalize_brand(
        {
            "logo": "logo.svg",
            "color": {"primary": "#B84130"},
            "typography": {
                "fonts": [
                    {"family": "Inter", "source": "google", "weight": [400, 700, "bold"]},
                    {
                        "family": "Brand Mono",
                        "source": "file",
                        "files": ["fonts/Mono-Regular.woff2"],
                    },
                ],
                "base": "Inter",
            },
        }
    )
    site = tmp_path / "site"
    out = brand.apply_brand(brand.Brand(data, base, "t"), site, offline=False)
    assert out.favicon
    assert out.head[0] == '<link rel="icon" type="image/svg+xml" href="assets/brand/favicon.svg">'
    assert out.logo_src == "assets/brand/logo.svg"
    assert (site / "assets/brand/logo.svg").is_file()
    assert (site / "assets/fonts/Mono-Regular.woff2").read_bytes() == b"font"
    assert (
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;700'
        '&amp;display=swap" crossorigin>'
    ) in out.head
    assert out.after_css[0] == (
        "<style>:root { --accent-color: #B84130; --accent-hover: #9c3729; "
        '--font-body: "Inter", system-ui, sans-serif; }</style>'
    )
    assert (
        '@font-face { font-family: "Brand Mono"; src: url("assets/fonts/Mono-Regular.woff2")'
        in out.after_css[1]
    )


def test_offline_builds_skip_hosted_fonts(tmp_path: Path, capsys) -> None:
    data = {"typography": {"fonts": [{"family": "Inter", "source": "google"}]}}
    out = brand.apply_brand(brand.Brand(data, tmp_path, "t"), tmp_path / "s", offline=True)
    assert not any("googleapis" in tag for tag in out.head)
    assert "is not loaded in an offline build" in capsys.readouterr().err


def test_unsafe_asset_names_and_missing_files_are_skipped(tmp_path: Path, capsys) -> None:
    data = {
        "typography": {
            "fonts": [{"family": "X", "source": "file", "files": ["a font.woff2", "missing.woff2"]}]
        }
    }
    (tmp_path / "a font.woff2").write_bytes(b"x")
    out = brand.apply_brand(brand.Brand(data, tmp_path, "t"), tmp_path / "s", offline=False)
    assert out.after_css == ()
    err = capsys.readouterr().err
    assert "use a file name made of letters" in err and "does not exist" in err


def test_logo_resolution_forms(tmp_path: Path) -> None:
    data = brand.normalize_brand(
        {
            "logo": {
                "images": {"mark": {"path": "img/mark.png", "alt": "Mark"}},
                "small": "mark",
                "medium": {"light": "img/light.png", "dark": "img/dark.png"},
            }
        }
    )
    b = brand.Brand(data, tmp_path, "t")
    assert brand.logo_file(b, "small") == tmp_path / "img/mark.png"
    assert brand.logo_file(b, "medium") == tmp_path / "img/light.png"
    assert brand.logo_file(b, "large") is None
    resource = brand.Brand(
        brand.normalize_brand(
            {
                "logo": {
                    "small": {"path": "img/icon.png", "alt": "Icon"},
                    "medium": {"path": "img/full.png", "alt": "Full"},
                }
            }
        ),
        tmp_path,
        "t",
    )
    assert brand.logo_file(resource, "small") == tmp_path / "img/icon.png"
    assert brand.logo_file(resource, "medium") == tmp_path / "img/full.png"


def test_font_weights() -> None:
    assert brand.font_weights(None) == "400;700"
    assert brand.font_weights([700, 300, 300, 5000, "x"]) == "300;700"
    assert brand.font_weights("600") == "600"
