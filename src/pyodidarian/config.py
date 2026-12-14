"""``_pyodidarian.yml``: load, validate, and rewrite.

Shared vocabulary with webrarian's ``_webrarian.yml``. Rules:

* A value of the wrong type is an error naming the key and the expected type.
* An underscored key is an error that gives the hyphenated spelling.
* An unknown key is a warning with the nearest real key. The ``brand:`` subtree is exempt
  (it follows Posit's brand.yml standard).
* A duplicate key is an error (PyYAML would silently keep the last one). Anchors, aliases and
  ``<<:`` merge keys work; a key written next to a merge overrides the merged one.
* Programmatic edits rewrite the whole file: comments are not preserved.

YAML 1.1 reads a bare ``off`` as ``false``; ``repl.share-links: off`` is accepted either way.
"""

from __future__ import annotations

import copy
import difflib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Any, Literal

import yaml
from packaging.requirements import InvalidRequirement, Requirement
from yaml.constructor import ConstructorError
from yaml.resolver import BaseResolver

from pyodidarian import _ui
from pyodidarian.errors import ConfigError

CONFIG_NAME = "_pyodidarian.yml"
LOCK_NAME = "pylock.pyodidarian.toml"

ShareLinks = Literal["open", "fixed", "off"]
ExtrasPolicy = Literal["ignore", "install"]
Theme = Literal["auto", "light", "dark"]

# --------------------------------------------------------------------------- schema
# Leaf kinds: "str", "str?" (null allowed), "bool", "list", "list?" (null = default),
# ("enum", choices), "brand". A nested dict is a section.
SCHEMA: dict[str, Any] = {
    "project": {"name": "str", "description": "str"},
    "pyodide": {"version": "str?"},
    "packages": {
        "requirements": "list",
        "requirements-file": "str?",
        "local": "list",
        "github": "list",
        "index-urls": "list",
        "extras": ("enum", ("ignore", "install")),
    },
    "files": {"include": "list", "exclude": "list", "mount-point": "str"},
    "repl": {
        "startup-script": "str?",
        "auto-open": "list?",
        "auto-run": "list",
        "share-links": ("enum", ("open", "fixed", "off")),
        "persist-edits": "bool",
        "panels": {
            "editor": "bool",
            "terminal": "bool",
            "files": "bool",
            "plot": "bool",
            "environment": "bool",
        },
    },
    "ui": {
        "theme": ("enum", ("auto", "light", "dark")),
        "loading": {"message": "str", "custom-html": "str?"},
        "custom-css": "str?",
        "meta": {
            "title": "str?",
            "description": "str?",
            "og-image": "str?",
            "og-type": "str",
            "site-url": "str?",
            "twitter-card": ("enum", ("summary", "summary_large_image")),
        },
    },
    "brand": "brand",
    # offline is strict: True means the built site makes no request to another origin.
    "build": {"output-dir": "str", "offline": "bool", "clean": "bool", "service-worker": "bool"},
}

# Keys from webrarian or from the TypeScript pyodidarian that users will carry over.
_RENAMED: dict[str, str] = {
    "webr": "pyodide",
    "packages.prebuilt": "packages.requirements",
    "packages.repos": "packages.index-urls",
    "repl.auto-run-files": "repl.auto-run",
}
_REMOVED: dict[str, str] = {
    "repl.allow-url-override": "was replaced by `repl.share-links` (open, fixed or off)",
}

_GITHUB_RE = re.compile(
    r"^(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/(?P<repo>[A-Za-z0-9._-]+)"
    r"(?P<subdir>(?:/[^@/\s]+)*)(?:@(?P<ref>[^\s@]+))?$"
)


# --------------------------------------------------------------------------- dataclasses
@dataclass(frozen=True)
class ProjectConfig:
    name: str
    description: str = ""


@dataclass(frozen=True)
class PyodideConfig:
    version: str | None = None  # None: the newest tested version (engine.default_version())


@dataclass(frozen=True)
class PackagesConfig:
    requirements: tuple[str, ...] = ()
    requirements_file: str | None = None
    local: tuple[str, ...] = ()
    github: tuple[str, ...] = ()
    index_urls: tuple[str, ...] = ()
    extras: ExtrasPolicy = "ignore"


@dataclass(frozen=True)
class FilesConfig:
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    mount_point: str = "/home/pyodide"


@dataclass(frozen=True)
class PanelsConfig:
    editor: bool = True
    terminal: bool = True
    files: bool = True
    plot: bool = True
    environment: bool = True


@dataclass(frozen=True)
class ReplConfig:
    startup_script: str | None = None
    auto_open: tuple[str, ...] | None = None  # None: the first included .py file (P6b)
    auto_run: tuple[str, ...] = ()
    share_links: ShareLinks = "open"
    panels: PanelsConfig = field(default_factory=PanelsConfig)
    # exlibris keeps each visitor's edits in their browser unless this is False.
    persist_edits: bool = True


@dataclass(frozen=True)
class LoadingConfig:
    message: str = "Loading Python…"
    # HTML that replaces the loading screen's contents; the screen and its status line,
    # where a load failure and the Reload button appear, stay.
    custom_html: str | None = None


@dataclass(frozen=True)
class MetaConfig:
    title: str | None = None
    description: str | None = None
    og_image: str | None = None
    og_type: str = "website"
    site_url: str | None = None
    twitter_card: Literal["summary", "summary_large_image"] = "summary"


@dataclass(frozen=True)
class UiConfig:
    # auto: exlibris shows a Settings gear and follows each visitor's choice, then their
    # system; light or dark pins the site to that scheme and hides the gear.
    theme: Theme = "auto"
    loading: LoadingConfig = field(default_factory=LoadingConfig)
    custom_css: str | None = None
    meta: MetaConfig = field(default_factory=MetaConfig)


@dataclass(frozen=True)
class BuildConfig:
    output_dir: str = "_site"
    offline: bool = False  # strict: no request to another origin at runtime (P6b)
    clean: bool = True
    service_worker: bool = False  # False: bind() writes a kill-switch sw.js (P6b)


@dataclass(frozen=True)
class Config:
    """A validated ``_pyodidarian.yml`` with every default filled in.

    ``root`` is the collection directory. ``raw`` is the mapping as written in the file (used
    to rewrite it; treat it as read-only). ``warnings`` are the unknown-key messages; call
    :func:`emit_warnings` once to print them.
    """

    root: Path
    project: ProjectConfig
    pyodide: PyodideConfig = field(default_factory=PyodideConfig)
    packages: PackagesConfig = field(default_factory=PackagesConfig)
    files: FilesConfig = field(default_factory=FilesConfig)
    repl: ReplConfig = field(default_factory=ReplConfig)
    ui: UiConfig = field(default_factory=UiConfig)
    brand: str | dict[str, Any] | None = None
    build: BuildConfig = field(default_factory=BuildConfig)
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    warnings: tuple[str, ...] = field(default=(), repr=False, compare=False)

    @property
    def path(self) -> Path:
        """The config file."""
        return self.root / CONFIG_NAME

    def to_dict(self) -> dict[str, Any]:
        """Every effective setting as a kebab-case mapping (what ``settings_get`` reads)."""
        return {
            "project": {"name": self.project.name, "description": self.project.description},
            "pyodide": {"version": self.pyodide.version},
            "packages": {
                "requirements": list(self.packages.requirements),
                "requirements-file": self.packages.requirements_file,
                "local": list(self.packages.local),
                "github": list(self.packages.github),
                "index-urls": list(self.packages.index_urls),
                "extras": self.packages.extras,
            },
            "files": {
                "include": list(self.files.include),
                "exclude": list(self.files.exclude),
                "mount-point": self.files.mount_point,
            },
            "repl": {
                "startup-script": self.repl.startup_script,
                "auto-open": None if self.repl.auto_open is None else list(self.repl.auto_open),
                "auto-run": list(self.repl.auto_run),
                "share-links": self.repl.share_links,
                "persist-edits": self.repl.persist_edits,
                "panels": {
                    "editor": self.repl.panels.editor,
                    "terminal": self.repl.panels.terminal,
                    "files": self.repl.panels.files,
                    "plot": self.repl.panels.plot,
                    "environment": self.repl.panels.environment,
                },
            },
            "ui": {
                "theme": self.ui.theme,
                "loading": {
                    "message": self.ui.loading.message,
                    "custom-html": self.ui.loading.custom_html,
                },
                "custom-css": self.ui.custom_css,
                "meta": {
                    "title": self.ui.meta.title,
                    "description": self.ui.meta.description,
                    "og-image": self.ui.meta.og_image,
                    "og-type": self.ui.meta.og_type,
                    "site-url": self.ui.meta.site_url,
                    "twitter-card": self.ui.meta.twitter_card,
                },
            },
            "brand": copy.deepcopy(self.brand),
            "build": {
                "output-dir": self.build.output_dir,
                "offline": self.build.offline,
                "clean": self.build.clean,
                "service-worker": self.build.service_worker,
            },
        }


# --------------------------------------------------------------------------- YAML reading
class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys instead of keeping the last one."""


_MERGE_TAG = "tag:yaml.org,2002:merge"


def _construct_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False):
    seen: dict[Any, yaml.Node] = {}
    for key_node, _ in node.value:
        if key_node.tag == _MERGE_TAG:
            continue  # `<<: *anchor`: construct_mapping merges it; explicit keys override
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            first = seen[key].start_mark.line + 1
            raise ConstructorError(
                None,
                None,
                f"duplicate key {key!r} (first defined at line {first})",
                key_node.start_mark,
            )
        seen[key] = key_node
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def load_yaml(data: bytes | str, *, source: str = CONFIG_NAME) -> Any:
    """Parse YAML with duplicate-key detection. Raises :class:`ConfigError` on bad YAML."""
    try:
        return yaml.load(data, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as err:
        mark = getattr(err, "problem_mark", None)
        problem = getattr(err, "problem", None) or str(err)
        where = f"line {mark.line + 1}, column {mark.column + 1}: " if mark else ""
        raise ConfigError(f"invalid YAML at {where}{problem}", source=source) from None


def read_raw(path: Path) -> dict[str, Any]:
    """The config file as a plain mapping (``{}`` for an empty file)."""
    data = load_yaml(Path(path).read_bytes(), source=Path(path).name)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(
            f"the file must be a mapping of sections, not {_describe(data)}",
            source=Path(path).name,
        )
    return data


# --------------------------------------------------------------------------- validation
def _describe(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return f"a boolean ({str(value).lower()})"
    if isinstance(value, (int, float)):
        return f"a number ({value})"
    if isinstance(value, str):
        return f"a string ({value!r})"
    if isinstance(value, list):
        return "a list"
    if isinstance(value, dict):
        return "a mapping"
    return type(value).__name__


def _hyphenate(key: str) -> str:
    return key.replace("_", "-")


def _known_elsewhere(key: str) -> str | None:
    for section, spec in SCHEMA.items():
        if isinstance(spec, dict) and key in spec:
            return f"{section}.{key}"
    return None


def _unknown_message(path: str, key: str, known: list[str]) -> str:
    """webrarian's wording (P3 Task 9), so both tools say the same thing; the suggestion is
    always the full dotted key."""
    full = f"{path}.{key}" if path else key
    ignored = f"`{full}` is not a pyodidarian setting and is ignored."
    if full in _RENAMED:
        guess: str | None = _RENAMED[full]
    elif close := difflib.get_close_matches(key, known, n=1, cutoff=0.6):
        guess = f"{path}.{close[0]}" if path else close[0]
    else:
        guess = _known_elsewhere(key) if path else None
    return f"{ignored} Did you mean `{guess}`?" if guess else ignored


class _Validator:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def section(self, value: Any, spec: dict[str, Any], path: str) -> dict[str, Any]:
        """Check keys of one mapping; return {key: value} of the known, well-formed keys."""
        if value is None:
            return {}
        if not isinstance(value, dict):
            where = f"`{path}`" if path else "the file"
            self.errors.append(f"{where} must be a mapping of settings, not {_describe(value)}")
            return {}
        out: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                self.errors.append(f"`{path}` has a non-text key {key!r}")
                continue
            full = f"{path}.{key}" if path else key
            if full in _REMOVED:
                self.errors.append(f"`{full}` {_REMOVED[full]}")
                continue
            if "_" in key:
                self.errors.append(
                    f"`{full}` uses an underscore; write `{_hyphenate(key)}` "
                    "(keys are lowercase with hyphens)"
                )
                continue
            if key not in spec:
                self.warnings.append(_unknown_message(path, key, list(spec)))
                continue
            out[key] = item
        return out

    def leaf(self, value: Any, kind: Any, path: str) -> Any:
        if value is None:
            return None
        if kind == "brand":
            if not isinstance(value, (str, dict)):
                self.errors.append(
                    f"`{path}` must be a path to a brand.yml file or a brand mapping, "
                    f"not {_describe(value)}"
                )
                return None
            return value
        if kind in ("str", "str?"):
            if not isinstance(value, str):
                self.errors.append(
                    f"`{path}` must be a string, not {_describe(value)}; quote it in the YAML"
                )
                return None
            return value
        if kind == "bool":
            if not isinstance(value, bool):
                self.errors.append(f"`{path}` must be true or false, not {_describe(value)}")
                return None
            return value
        if kind in ("list", "list?"):
            if not isinstance(value, list):
                hint = f"; write `[{value}]`" if isinstance(value, str) else ""
                self.errors.append(
                    f"`{path}` must be a list of strings, not {_describe(value)}{hint}"
                )
                return None
            items: list[str] = []
            for i, item in enumerate(value):
                if not isinstance(item, str):
                    self.errors.append(
                        f"`{path}[{i}]` must be a string, not {_describe(item)}; quote it"
                    )
                else:
                    items.append(item)
            return tuple(items)
        if isinstance(kind, tuple) and kind[0] == "enum":
            choices = kind[1]
            if path == "repl.share-links" and value is False:
                return "off"  # YAML 1.1 reads a bare `off` as false
            if value not in choices:
                self.errors.append(
                    f"`{path}` must be one of {', '.join(choices)}, not {_describe(value)}"
                )
                return None
            return value
        raise AssertionError(f"unknown schema kind {kind!r}")


def _check_requirement(text: str, where: str, errors: list[str]) -> None:
    try:
        req = Requirement(text)
    except InvalidRequirement as err:
        errors.append(f"`{where}` is not a valid requirement ({text!r}): {err}")
        return
    if req.url:
        errors.append(
            f"`{where}` ({text!r}) is a direct URL requirement, which is not supported; "
            "use packages.local or packages.github"
        )


def parse_github_spec(spec: str) -> tuple[str, str, str, str | None]:
    """``owner/repo[/subdir][@ref]`` -> ``(owner, repo, subdir, ref)``; subdir may be ``""``.

    Raises :class:`ValueError` with a readable message for anything else.
    """
    m = _GITHUB_RE.match(spec.strip())
    if not m or m.group("repo") in (".", ".."):
        raise ValueError(
            f"{spec!r} is not a GitHub package spec; use owner/repo, owner/repo@ref or "
            "owner/repo/subdir@ref"
        )
    subdir = m.group("subdir").strip("/")
    if any(part in (".", "..") for part in subdir.split("/") if part):
        raise ValueError(f"{spec!r}: the subdirectory may not contain '.' or '..'")
    return m.group("owner"), m.group("repo"), subdir, m.group("ref")


def _check_pattern(text: str, where: str, errors: list[str]) -> None:
    if not text.strip():
        errors.append(f"`{where}` is empty")
    elif text.startswith("!"):
        errors.append(
            f"`{where}` ({text!r}): negated patterns are not supported; remove the path from "
            "files.include or add it to files.exclude instead"
        )
    elif "\\" in text:
        errors.append(f"`{where}` ({text!r}): use forward slashes in file patterns")


def parse_config(raw: Mapping[str, Any], *, root: Path, source: str = CONFIG_NAME) -> Config:
    """Validate a raw mapping into a :class:`Config`. Raises :class:`ConfigError` listing
    every problem; unknown keys become ``Config.warnings``."""
    v = _Validator()
    top = v.section(dict(raw), SCHEMA, "")

    def sec(name: str) -> dict[str, Any]:
        return v.section(top.get(name), SCHEMA[name], name)

    def leaf(section: dict[str, Any], spec: dict[str, Any], prefix: str, key: str) -> Any:
        return v.leaf(section.get(key), spec[key], f"{prefix}.{key}")

    project = sec("project")
    pyodide = sec("pyodide")
    packages = sec("packages")
    files = sec("files")
    repl = sec("repl")
    ui = sec("ui")
    build = sec("build")
    panels = v.section(repl.get("panels"), SCHEMA["repl"]["panels"], "repl.panels")
    loading = v.section(ui.get("loading"), SCHEMA["ui"]["loading"], "ui.loading")
    meta = v.section(ui.get("meta"), SCHEMA["ui"]["meta"], "ui.meta")

    pk, fl, rp, us, bd = (SCHEMA[k] for k in ("packages", "files", "repl", "ui", "build"))

    name = leaf(project, SCHEMA["project"], "project", "name") or Path(root).resolve().name
    description = leaf(project, SCHEMA["project"], "project", "description") or ""
    version = leaf(pyodide, SCHEMA["pyodide"], "pyodide", "version")

    requirements = leaf(packages, pk, "packages", "requirements") or ()
    for i, text in enumerate(requirements):
        _check_requirement(text, f"packages.requirements[{i}]", v.errors)
    github = leaf(packages, pk, "packages", "github") or ()
    for i, spec in enumerate(github):
        try:
            parse_github_spec(spec)
        except ValueError as err:
            v.errors.append(f"`packages.github[{i}]`: {err}")
    index_urls = leaf(packages, pk, "packages", "index-urls") or ()
    for i, url in enumerate(index_urls):
        if not url.startswith(("https://", "http://")):
            v.errors.append(f"`packages.index-urls[{i}]` ({url!r}) must be an http(s) URL")

    include = leaf(files, fl, "files", "include") or ()
    exclude = leaf(files, fl, "files", "exclude") or ()
    for key, patterns in (("include", include), ("exclude", exclude)):
        for i, pattern in enumerate(patterns):
            _check_pattern(pattern, f"files.{key}[{i}]", v.errors)
    mount_point = leaf(files, fl, "files", "mount-point") or "/home/pyodide"
    if not mount_point.startswith("/"):
        v.errors.append(f"`files.mount-point` ({mount_point!r}) must be an absolute path")

    output_dir = leaf(build, bd, "build", "output-dir")
    if output_dir is not None and not output_dir.strip():
        v.errors.append("`build.output-dir` is empty")

    def flag(section: dict[str, Any], spec: dict[str, Any], prefix: str, key: str, default: bool):
        value = leaf(section, spec, prefix, key)
        return default if value is None else value

    panel_spec = rp["panels"]
    config = Config(
        root=Path(root),
        project=ProjectConfig(name=name, description=description),
        pyodide=PyodideConfig(version=version),
        packages=PackagesConfig(
            requirements=requirements,
            requirements_file=leaf(packages, pk, "packages", "requirements-file"),
            local=leaf(packages, pk, "packages", "local") or (),
            github=github,
            index_urls=index_urls,
            extras=leaf(packages, pk, "packages", "extras") or "ignore",
        ),
        files=FilesConfig(include=include, exclude=exclude, mount_point=mount_point),
        repl=ReplConfig(
            startup_script=leaf(repl, rp, "repl", "startup-script"),
            auto_open=leaf(repl, rp, "repl", "auto-open"),
            auto_run=leaf(repl, rp, "repl", "auto-run") or (),
            share_links=leaf(repl, rp, "repl", "share-links") or "open",
            panels=PanelsConfig(
                **{k: flag(panels, panel_spec, "repl.panels", k, True) for k in panel_spec}
            ),
            persist_edits=flag(repl, rp, "repl", "persist-edits", True),
        ),
        ui=UiConfig(
            theme=leaf(ui, us, "ui", "theme") or "auto",
            loading=LoadingConfig(
                message=leaf(loading, us["loading"], "ui.loading", "message") or "Loading Python…",
                custom_html=leaf(loading, us["loading"], "ui.loading", "custom-html"),
            ),
            custom_css=leaf(ui, us, "ui", "custom-css"),
            meta=MetaConfig(
                title=leaf(meta, us["meta"], "ui.meta", "title"),
                description=leaf(meta, us["meta"], "ui.meta", "description"),
                og_image=leaf(meta, us["meta"], "ui.meta", "og-image"),
                og_type=leaf(meta, us["meta"], "ui.meta", "og-type") or "website",
                site_url=leaf(meta, us["meta"], "ui.meta", "site-url"),
                twitter_card=leaf(meta, us["meta"], "ui.meta", "twitter-card") or "summary",
            ),
        ),
        brand=v.leaf(top.get("brand"), "brand", "brand"),
        build=BuildConfig(
            output_dir=output_dir or "_site",
            offline=flag(build, bd, "build", "offline", False),
            clean=flag(build, bd, "build", "clean", True),
            service_worker=flag(build, bd, "build", "service-worker", False),
        ),
        raw=copy.deepcopy(dict(raw)),
        warnings=tuple(v.warnings),
    )
    if v.errors:
        raise ConfigError(v.errors, source=source)
    return config


def load_config(root: Path | str) -> Config:
    """Read and validate ``<root>/_pyodidarian.yml``. Does not print warnings."""
    root = Path(root)
    path = root / CONFIG_NAME
    if not path.is_file():
        raise ConfigError(
            f"no {CONFIG_NAME} in {root}; run `pyodidarian catalog` first", source=CONFIG_NAME
        )
    return parse_config(read_raw(path), root=root)


def emit_warnings(config: Config) -> None:
    """Print each unknown-key warning once (``! ...``)."""
    for message in config.warnings:
        _ui.warning(message)


# --------------------------------------------------------------------------- writing
def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, PurePath):
        return value.as_posix()
    return value


def dump_yaml(data: Mapping[str, Any]) -> str:
    return yaml.safe_dump(
        _plain(data), sort_keys=False, allow_unicode=True, default_flow_style=False, width=100
    )


def write_config(raw: Mapping[str, Any], path: Path) -> Config:
    """Validate ``raw``, write it to ``path`` atomically, and return the new :class:`Config`.

    The text goes to a temporary file next to ``path``, is read back and validated, and only
    then replaces ``path``. Any failure leaves the existing file untouched. A
    ``repl.share-links`` of ``False`` (a bare ``off`` read back from the file) is written as
    ``'off'``, whichever setting the rewrite is for.
    """
    path = Path(path)
    plain = _plain(raw)
    repl = plain.get("repl")
    if isinstance(repl, dict) and repl.get("share-links") is False:
        repl["share-links"] = "off"  # YAML 1.1's bare `off`; dump_yaml quotes the mode
    parse_config(plain, root=path.parent, source=path.name)  # fail before touching disk
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(dump_yaml(plain), encoding="utf-8", newline="\n")
        reread = read_raw(tmp)
        if reread != plain:
            raise ConfigError(
                "the rewritten file did not read back identically; nothing was changed",
                source=path.name,
            )
        config = parse_config(reread, root=path.parent, source=path.name)
        os.replace(tmp, path)
        return config
    finally:
        tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- settings keys
def normalize_key(key: str) -> tuple[str, ...]:
    """``'build/output_dir'`` -> ``('build', 'output-dir')``.

    ``.`` or ``/`` separate segments; underscores become hyphens and letters are lower-cased,
    except inside ``brand`` (brand.yml keeps its own spelling).
    """
    parts = [p for p in re.split(r"[./]", key.strip()) if p]
    if not parts:
        raise ConfigError(f"{key!r} is not a settings key", source=CONFIG_NAME)
    out: list[str] = []
    for i, part in enumerate(parts):
        if i > 0 and out[0] == "brand":
            out.append(part)
        else:
            out.append(part.strip().lower().replace("_", "-"))
    return tuple(out)


def check_key(parts: tuple[str, ...]) -> None:
    """Raise :class:`ConfigError` unless ``parts`` names a real setting (or lies in brand)."""
    spec: Any = SCHEMA
    for depth, part in enumerate(parts):
        if spec == "brand":
            return
        if not isinstance(spec, dict) or part not in spec:
            prefix = ".".join(parts[:depth])
            known = list(spec) if isinstance(spec, dict) else []
            raise ConfigError(
                _unknown_message(prefix, part, known).replace(" and is ignored", ""),
                source=CONFIG_NAME,
            )
        spec = spec[part]


def _setting_value(parts: tuple[str, ...], value: Any) -> Any:
    """YAML 1.1 reads a bare ``off`` as ``false``, so ``settings-set repl.share-links=off``
    arrives here as ``False``. Store the mode ``'off'``, which :func:`dump_yaml` quotes."""
    if parts == ("repl", "share-links") and value is False:
        return "off"
    return value


def apply_update(
    raw: dict[str, Any], parts: tuple[str, ...], value: Any, *, _prefix: tuple[str, ...] = ()
) -> None:
    """Set ``raw[parts...] = value`` in place. ``None`` deletes the key (back to the default);
    a mapping value is merged key by key (keys normalized) into the existing mapping.
    ``repl.share-links: False`` (a bare YAML ``off``) is stored as ``'off'``."""
    node = raw
    for depth, part in enumerate(parts[:-1]):
        child = node.get(part)
        if child is None:
            if value is None:
                return
            child = {}
            node[part] = child
        elif not isinstance(child, dict):
            where = ".".join(parts[: depth + 1])
            raise ConfigError(
                f"`{where}` is {_describe(child)}, not a mapping; set `{where}` itself instead",
                source=CONFIG_NAME,
            )
        node = child
    last = parts[-1]
    if value is None:
        node.pop(last, None)
    elif isinstance(value, Mapping):
        target = node.get(last)
        if not isinstance(target, dict):
            target = {}
            node[last] = target
        for k, v in value.items():
            sub = (str(k),) if (_prefix + parts)[0] == "brand" else normalize_key(str(k))
            apply_update(target, sub, v, _prefix=_prefix + parts)
    else:
        node[last] = _plain(_setting_value(_prefix + parts, value))


_YAML_NULLS = frozenset({"null", "Null", "NULL", "~"})


def _schema_kind(parts: tuple[str, ...]) -> Any:
    """The schema entry at ``parts`` (a leaf kind or a section), or None when unknown."""
    spec: Any = SCHEMA
    for part in parts:
        if not isinstance(spec, dict) or part not in spec:
            return None
        spec = spec[part]
    return spec


def parse_assignment(text: str) -> tuple[str, Any]:
    """``'build.offline=true'`` -> ``('build.offline', True)`` (the CLI's settings-set form).

    The value is read as a YAML scalar or flow collection, so ``[numpy, pandas]`` is a list.
    A blank value or an explicit ``null``/``~`` means "back to the default". Text that YAML
    would turn into something else stays text: a value YAML reads as nothing (``#1`` is a
    YAML comment, as is ``#333`` under ``brand``), and, for a string setting such as
    ``project.name``, a value YAML reads as a boolean, number or mapping (``on``, ``2024``,
    ``Demo: part 1``) or cannot parse at all.
    """
    key, sep, value = text.partition("=")
    if not sep or not key.strip():
        raise ConfigError(f"{text!r} is not KEY=VALUE", source=CONFIG_NAME)
    key, value = key.strip(), value.strip()
    if not value or value in _YAML_NULLS:
        return key, None
    wants_text = _schema_kind(normalize_key(key)) in ("str", "str?")
    try:
        parsed = load_yaml(value, source="settings-set")
    except ConfigError:
        if wants_text:
            return key, value
        raise
    if parsed is None or (wants_text and not isinstance(parsed, str)):
        return key, value
    return key, parsed


def default_raw(name: str) -> dict[str, Any]:
    """The mapping ``catalog()`` writes for a new collection."""
    return {
        "project": {"name": name, "description": ""},
        "packages": {"requirements": []},
        "files": {"include": [], "exclude": []},
        "build": {"output-dir": "_site"},
    }
