"""Branding from Posit's brand.yml: normalised once, then turned into the page's theme.

The running viewer is themed through exlibris's theming contract: CSS custom properties on
``:root`` (``--accent-color``, ``--bg-primary``, ``--bg-secondary``, ``--text-primary``,
``--font-body``, ``--font-mono`` and the optional shades). exlibris declares its defaults in
``:where(:root)``, which has zero specificity, so the plain ``:root`` rule written here wins.
exlibris switches every default a producer leaves unset to its dark palette when the visitor's
system is in dark mode, so a light palette is scoped to ``prefers-color-scheme: light`` and
only a dark one applies in both schemes (:func:`root_rule`). The mapping and the derived
shades match webrarian's, so a brand looks the same in both tools.

Every value that reaches CSS or HTML is validated as a CSS token or escaped: a colour that
would close the ``<style>`` element is dropped with a warning, never written.
"""

from __future__ import annotations

import copy
import html
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pyodidarian import _ui
from pyodidarian.config import Config, load_yaml
from pyodidarian.errors import ConfigError

BRAND_FILE = "_brand.yml"
THEME_COLORS = (
    "foreground",
    "background",
    "primary",
    "secondary",
    "tertiary",
    "success",
    "info",
    "warning",
    "danger",
    "light",
    "dark",
)
TYPOGRAPHY_ROLES = ("base", "headings", "monospace", "monospace-inline", "monospace-block")
ICON_TYPES = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".gif": "image/gif",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
FONT_HOSTS = {"google": "https://fonts.googleapis.com", "bunny": "https://fonts.bunny.net"}

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_COLOR_FUNCTION = re.compile(r"^(?:rgb|rgba|hsl|hsla)\([0-9.,%\s/deg]+\)$")
_COLOR_WORD = re.compile(r"^[a-zA-Z]{3,20}$")
_FAMILY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,62}$")
_SITE_URL = re.compile(r"^https?://[^\s\"'<>]+$")
_ASSET_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class Brand:
    """A normalised brand. Relative paths in it resolve against ``base``."""

    data: dict[str, Any]
    base: Path
    source: str

    def get(self, *keys: str) -> Any:
        node: Any = self.data
        for key in keys:
            if not isinstance(node, Mapping):
                return None
            node = node.get(key)
        return node


# --------------------------------------------------------------------------- loading
def normalize_brand(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Expand brand.yml's shorthands so the rest of the code sees one shape.

    ``logo: x.png`` is one logo at every size; ``typography: {base: Inter}`` is
    ``{base: {family: Inter}}``; ``meta.name: {full, short}`` becomes its full name; a theme
    colour that names a palette entry (``primary: brick``) becomes that entry's value.
    """
    brand = copy.deepcopy(dict(raw))
    logo = brand.get("logo")
    if isinstance(logo, str):
        brand["logo"] = {"small": logo, "medium": logo, "large": logo}
    typography = brand.get("typography")
    if isinstance(typography, dict):
        for role in TYPOGRAPHY_ROLES:
            if isinstance(typography.get(role), str):
                typography[role] = {"family": typography[role]}
    meta = brand.get("meta")
    if isinstance(meta, dict) and isinstance(meta.get("name"), dict):
        meta["name"] = meta["name"].get("full") or meta["name"].get("short")
    color = brand.get("color")
    if isinstance(color, dict):
        palette = color.get("palette") if isinstance(color.get("palette"), dict) else {}
        for name in THEME_COLORS:
            value = color.get(name)
            if isinstance(value, str) and value in palette:
                color[name] = palette[value]
    return brand


def _read_brand_file(path: Path, label: str) -> Brand:
    data = load_yaml(path.read_bytes(), source=label)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"{label} must be a brand.yml mapping", source=label)
    return Brand(normalize_brand(data), path.parent, label)


def load_brand(config: Config) -> Brand | None:
    """The collection's brand: ``brand:`` (a path relative to the root, or an inline
    mapping), else ``_brand.yml`` next to ``_pyodidarian.yml``, else None."""
    spec = config.brand
    if isinstance(spec, str):
        path = config.root / spec
        if not path.is_file():
            raise ConfigError(f"`brand` names {spec}, which does not exist")
        return _read_brand_file(path, spec)
    if isinstance(spec, dict):
        return Brand(normalize_brand(spec), config.root, "brand: in _pyodidarian.yml")
    default = config.root / BRAND_FILE
    if default.is_file():
        return _read_brand_file(default, BRAND_FILE)
    return None


# --------------------------------------------------------------------------- CSS tokens
def css_color(value: Any, field: str) -> str | None:
    """A hex colour, ``rgb()``/``hsl()`` of plain numbers, or a colour keyword; else None
    with a warning. None in, None out."""
    if value is None:
        return None
    if isinstance(value, str) and (
        _HEX.match(value) or _COLOR_FUNCTION.match(value) or _COLOR_WORD.match(value)
    ):
        return value
    _ui.warning(f"Ignoring `{field}`: {value!r} is not a CSS colour")
    return None


def css_font_family(value: Any, field: str) -> str | None:
    """A plain font family name (letters, digits, spaces, ``_`` and ``-``); else None."""
    if value is None:
        return None
    if isinstance(value, str) and _FAMILY.match(value):
        return value
    _ui.warning(f"Ignoring `{field}`: {value!r} is not a font family name")
    return None


def site_url(value: Any, field: str = "ui.meta.site-url") -> str | None:
    """An http(s) URL without its trailing slash; else None with a warning."""
    if value is None:
        return None
    if isinstance(value, str) and _SITE_URL.match(value):
        return value.rstrip("/")
    _ui.warning(f"Ignoring `{field}`: {value!r} is not an http(s) URL")
    return None


def hex_rgb(value: str | None) -> tuple[int, int, int] | None:
    """``'#b84130'`` -> ``(184, 65, 48)``; alpha is ignored; anything else is None."""
    if not isinstance(value, str) or not _HEX.match(value):
        return None
    digits = value[1:]
    if len(digits) <= 4:
        digits = "".join(ch * 2 for ch in digits[:3])
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def mix(a: tuple[int, int, int], b: tuple[int, int, int], weight: float) -> str:
    """``a * weight + b * (1 - weight)`` as ``#rrggbb``."""
    r, g, bl = (round(x * weight + y * (1 - weight)) for x, y in zip(a, b, strict=True))
    return f"#{r:02x}{g:02x}{bl:02x}"


_SHADES = {
    "--bg-secondary": 0.92,
    "--bg-tertiary": 0.84,
    "--border-color": 0.72,
    "--text-secondary": 0.30,
}


def derived_colors(accent: str | None, bg: str | None, fg: str | None) -> dict[str, str]:
    """The contract's secondary shades, derived from the brand's colours.

    exlibris's own shades are tuned to its palettes; once a brand sets the background or the
    text colour they would put branded text on unbranded headers and gutters. Hex colours are
    mixed here (the terminal's canvas needs a plain colour); other forms are mixed by the
    browser from the variables, so no user text is spliced in.
    """
    out: dict[str, str] = {}
    if bg is not None or fg is not None:
        bg_rgb, fg_rgb = hex_rgb(bg), hex_rgb(fg)
        for name, weight in _SHADES.items():
            if bg_rgb and fg_rgb:
                out[name] = mix(bg_rgb, fg_rgb, weight)
            else:
                percent = round(weight * 100)
                out[name] = f"color-mix(in srgb, var(--bg-primary) {percent}%, var(--text-primary))"
    if accent is not None:
        accent_rgb = hex_rgb(accent)
        out["--accent-hover"] = (
            mix(accent_rgb, (0, 0, 0), 0.85)
            if accent_rgb
            else "color-mix(in srgb, var(--accent-color) 85%, black)"
        )
    return out


def css_variables(brand: Brand | None) -> dict[str, str]:
    """The theming-contract variables a brand sets, in a stable order."""
    if brand is None:
        return {}
    accent = css_color(brand.get("color", "primary"), "brand.color.primary")
    bg = css_color(brand.get("color", "background"), "brand.color.background")
    fg = css_color(brand.get("color", "foreground"), "brand.color.foreground")
    out: dict[str, str] = {}
    if accent:
        out["--accent-color"] = accent
    if bg:
        out["--bg-primary"] = bg
    if fg:
        out["--text-primary"] = fg
    out.update(derived_colors(accent, bg, fg))
    body = css_font_family(
        brand.get("typography", "base", "family"), "brand.typography.base.family"
    )
    mono = css_font_family(
        brand.get("typography", "monospace", "family"), "brand.typography.monospace.family"
    )
    if body:
        out["--font-body"] = f'"{body}", system-ui, sans-serif'
    if mono:
        out["--font-mono"] = f'"{mono}", ui-monospace, monospace'
    return out


DARK_LUMINANCE = 0.5


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    """WCAG 2 relative luminance of an sRGB colour: 0 for black, 1 for white."""

    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def is_dark_palette(variables: Mapping[str, str]) -> bool:
    """True when the brand sets both the background and the text colour and the background
    is a hex colour darker than ``DARK_LUMINANCE``. Only such a palette applies in both
    colour schemes; any other (a non-hex background counts as light) is light-only."""
    if "--bg-primary" not in variables or "--text-primary" not in variables:
        return False
    rgb = hex_rgb(variables["--bg-primary"])
    return rgb is not None and relative_luminance(rgb) < DARK_LUMINANCE


def _is_surface(name: str) -> bool:
    """The surface and text variables, which go together (P1's theming contract)."""
    return name.startswith(("--bg-", "--text-")) or name == "--border-color"


def _declarations(variables: Mapping[str, str]) -> str:
    return " ".join(f"{name}: {value};" for name, value in variables.items())


def root_rule(variables: Mapping[str, str]) -> str:
    """The ``<style>`` element that sets ``variables``, or ``""`` when there are none.

    The accent and the fonts go on ``:root`` for both colour schemes. The surface and text
    colours (``--bg-*``, ``--text-*``, ``--border-color``) go inside
    ``@media (prefers-color-scheme: light)`` unless the palette is dark: in dark mode exlibris
    switches every default a producer leaves unset to its dark palette and keeps oneDark's
    syntax colours, so a light palette there would sit under light text (P1's theming
    contract). A dark palette sets all six surface and text variables, in both schemes.
    """
    if not variables:
        return ""
    if is_dark_palette(variables):
        both, light = dict(variables), {}
    else:
        both = {k: v for k, v in variables.items() if not _is_surface(k)}
        light = {k: v for k, v in variables.items() if _is_surface(k)}
    rules = []
    if both:
        rules.append(f":root {{ {_declarations(both)} }}")
    if light:
        rules.append(
            f"@media (prefers-color-scheme: light) {{ :root {{ {_declarations(light)} }} }}"
        )
    return f"<style>{' '.join(rules)}</style>"


# --------------------------------------------------------------------------- assets
def font_weights(weight: Any) -> str:
    """Weights for a Google or Bunny font URL: integers 1-1000, sorted, joined by ``;``."""
    values = weight if isinstance(weight, list) else [weight]
    found: set[int] = set()
    for value in values:
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if 1 <= number <= 1000:
            found.add(number)
    return ";".join(str(w) for w in sorted(found or {400, 700}))


def _copy_asset(source: Path, site: Path, rel_dir: str, name: str | None = None) -> str | None:
    target_name = name or source.name
    if not _ASSET_NAME.match(target_name):
        _ui.warning(
            f"Skipping {source.name}: use a file name made of letters, digits, '.', '_' and '-'"
        )
        return None
    if not source.is_file():
        _ui.warning(f"Skipping {source}: the file does not exist")
        return None
    dest = site / rel_dir / target_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    return f"{rel_dir}/{target_name}"


def logo_file(brand: Brand, size: str) -> Path | None:
    """The file for ``logo.<size>``: a path, a name in ``logo.images``, a ``{path, alt}``
    resource, or ``{light, dark}`` (the light variant). None when the brand has no such logo."""
    logo = brand.get("logo")
    if not isinstance(logo, Mapping):
        return None
    value = logo.get(size)
    if isinstance(value, Mapping) and "path" not in value:
        value = value.get("light") or value.get("dark")
    images = logo.get("images") if isinstance(logo.get("images"), Mapping) else {}
    if isinstance(value, str) and value in images:
        value = images[value]
    if isinstance(value, Mapping):
        value = value.get("path")
    return brand.base / value if isinstance(value, str) else None


@dataclass(frozen=True)
class BrandOutput:
    """What a brand adds to the page."""

    head: tuple[str, ...] = ()
    after_css: tuple[str, ...] = ()
    logo_src: str | None = None
    favicon: bool = False


def _font_tags(brand: Brand, site: Path, *, offline: bool) -> tuple[list[str], list[str]]:
    fonts = brand.get("typography", "fonts")
    head: list[str] = []
    faces: list[str] = []
    hosted: dict[str, list[str]] = {}
    for font in fonts if isinstance(fonts, list) else []:
        if not isinstance(font, Mapping):
            continue
        source = font.get("source", "system")
        family = css_font_family(font.get("family"), "brand.typography.fonts.family")
        if family is None:
            continue
        if source in FONT_HOSTS:
            if offline:
                _ui.warning(
                    f"The {source} font {family!r} is not loaded in an offline build (that would "
                    "be a request to another site); the page falls back to the next font"
                )
                continue
            spec = f"{family.replace(' ', '+')}:wght@{font_weights(font.get('weight'))}"
            hosted.setdefault(source, []).append(spec)
        elif source == "file":
            files = font.get("files") if isinstance(font.get("files"), list) else []
            for entry in files:
                path = entry if isinstance(entry, str) else (entry or {}).get("path")
                if not isinstance(path, str):
                    continue
                rel = _copy_asset(brand.base / path, site, "assets/fonts")
                if rel is None:
                    continue
                weight = 400 if isinstance(entry, str) else entry.get("weight", 400)
                style = "normal" if isinstance(entry, str) else entry.get("style", "normal")
                if style not in ("normal", "italic", "oblique"):
                    style = "normal"
                weight_text = font_weights(weight).split(";")[0]
                faces.append(
                    f'@font-face {{ font-family: "{family}"; src: url("{rel}"); '
                    f"font-weight: {weight_text}; font-style: {style}; }}"
                )
    for source, specs in hosted.items():
        host = FONT_HOSTS[source]
        url = f"{host}/css2?family={'&family='.join(specs)}&display=swap"
        head.append(f'<link rel="preconnect" href="{host}">')
        if source == "google":
            head.append('<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>')
        head.append(f'<link rel="stylesheet" href="{html.escape(url)}" crossorigin>')
    after = [f"<style>{' '.join(faces)}</style>"] if faces else []
    return head, after


def apply_brand(brand: Brand | None, site: Path, *, offline: bool) -> BrandOutput:
    """Copy the brand's logo, favicon and font files into ``site/assets`` and return the tags
    that use them, plus the ``:root`` theming rule."""
    if brand is None:
        return BrandOutput()
    head, after = _font_tags(brand, site, offline=offline)
    favicon = False
    small = logo_file(brand, "small")
    if small is not None:
        kind = ICON_TYPES.get(small.suffix.lower())
        if kind is None:
            _ui.warning(f"Ignoring the favicon {small.name}: use {', '.join(ICON_TYPES)}")
        else:
            rel = _copy_asset(small, site, "assets/brand", f"favicon{small.suffix.lower()}")
            if rel:
                head.insert(0, f'<link rel="icon" type="{kind}" href="{rel}">')
                favicon = True
    logo_src = None
    large = logo_file(brand, "medium") or logo_file(brand, "large")
    if large is not None:
        logo_src = _copy_asset(large, site, "assets/brand", f"logo{large.suffix.lower()}")
    rule = root_rule(css_variables(brand))
    if rule:
        after.insert(0, rule)
    return BrandOutput(tuple(head), tuple(after), logo_src, favicon)
