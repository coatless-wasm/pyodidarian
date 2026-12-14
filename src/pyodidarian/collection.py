"""Collections: create them, find them, read and change their settings."""

from __future__ import annotations

import os
import shutil
import string
import tempfile
import tomllib
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from pyodidarian import _ui
from pyodidarian.config import (
    CONFIG_NAME,
    Config,
    apply_update,
    check_key,
    default_raw,
    emit_warnings,
    load_config,
    normalize_key,
    read_raw,
    write_config,
)
from pyodidarian.errors import ConfigError, FilesError, PyodidarianError

Template = Literal["minimal", "data-analysis", "package"]
TEMPLATES: tuple[str, ...] = ("minimal", "data-analysis", "package")
_PACKAGE_DIR = Path(__file__).parent

PathLike = str | os.PathLike[str]


def is_collection(path: PathLike = ".") -> bool:
    """True when ``path`` itself holds a ``_pyodidarian.yml``."""
    return (Path(path) / CONFIG_NAME).is_file()


def collection_root(path: PathLike = ".") -> Path | None:
    """The nearest directory at or above ``path`` holding ``_pyodidarian.yml``, or None."""
    start = Path(path).resolve()
    if start.is_file():
        start = start.parent
    for candidate in (start, *start.parents):
        if (candidate / CONFIG_NAME).is_file():
            return candidate
    return None


def require_root(path: PathLike = ".") -> Path:
    """Like :func:`collection_root` but raises :class:`ConfigError` when there is none."""
    root = collection_root(path)
    if root is None:
        raise ConfigError(
            f"{Path(path).resolve()} is not inside a pyodidarian collection (no {CONFIG_NAME} "
            "here or in any parent directory); run `pyodidarian catalog` to start one",
            source=CONFIG_NAME,
        )
    return root


def collection_settings(path: PathLike = ".") -> Config:
    """Read and validate the collection's settings; unknown-key warnings are printed."""
    config = load_config(require_root(path))
    emit_warnings(config)
    return config


def settings_get(config: Config | Mapping[str, Any], key: str, default: Any = None) -> Any:
    """One setting by dotted (or slashed) key, e.g. ``settings_get(c, "build.output-dir")``.

    Unset or missing keys return ``default``. Underscores and hyphens are interchangeable.
    """
    node: Any = config.to_dict() if isinstance(config, Config) else config
    for part in normalize_key(key):
        if not isinstance(node, Mapping) or part not in node:
            return default
        node = node[part]
    return default if node is None else node


def _leaf_paths(parts: tuple[str, ...], value: Any) -> Iterator[tuple[str, ...]]:
    if isinstance(value, Mapping) and value and parts[0] != "brand":
        for k, v in value.items():
            yield from _leaf_paths(parts + normalize_key(str(k)), v)
    else:
        yield parts


def settings_set(
    path: PathLike = ".", updates: Mapping[str, Any] | None = None, **kwargs: Any
) -> Config:
    """Change settings and rewrite ``_pyodidarian.yml``; returns the new :class:`Config`.

    Keys may use ``.`` or ``/`` and underscores or hyphens:
    ``settings_set(".", {"build.output-dir": "site"})`` or
    ``settings_set(build={"output_dir": "site"})``. A mapping value is merged; ``None`` removes
    the key so its default applies. The file is written to a temporary name, read back and
    validated, then renamed into place. Comments in the file are not preserved.
    """
    root = require_root(path)
    merged: dict[str, Any] = {**(updates or {}), **kwargs}
    if not merged:
        raise ConfigError("settings_set() needs at least one setting to change", source=CONFIG_NAME)
    raw = read_raw(root / CONFIG_NAME)
    changed: list[str] = []
    for key, value in merged.items():
        parts = normalize_key(key)
        for leaf in _leaf_paths(parts, value):
            check_key(leaf)
            changed.append(".".join(leaf))
        apply_update(raw, parts, value)
    config = write_config(raw, root / CONFIG_NAME)
    emit_warnings(config)
    _ui.success(f"Updated {', '.join(changed)} in {CONFIG_NAME}")
    return config


# --------------------------------------------------------------------------- catalog
def _merge_requirements(*groups: Iterable[str]) -> list[str]:
    out: dict[str, str] = {}
    for group in groups:
        for text in group:
            out.setdefault(str(canonicalize_name(Requirement(text).name)), text)
    return list(out.values())


def _copy_template(name: str, root: Path) -> list[str]:
    """Copy ``_templates/<name>/`` into ``root`` without overwriting; return what was made."""
    source = _PACKAGE_DIR / "_templates" / name
    made: list[str] = []
    if not source.is_dir():
        return made
    import_name = str(canonicalize_name(root.name)).replace("-", "_")
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            project_name = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["name"]
            import_name = str(canonicalize_name(project_name)).replace("-", "_")
        except (UnicodeDecodeError, tomllib.TOMLDecodeError, KeyError, TypeError):
            pass
    for item in sorted(source.rglob("*")):
        if item.is_dir():
            continue
        rel = item.relative_to(source)
        is_template = rel.suffix == ".tmpl"
        target = root / (rel.with_suffix("") if is_template else rel)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if is_template:
            text = string.Template(item.read_text(encoding="utf-8"))
            target.write_text(text.substitute(import_name=import_name), encoding="utf-8")
        else:
            shutil.copyfile(item, target)
        made.append(target.relative_to(root).as_posix())
    return made


def _template_settings(template: str) -> tuple[list[str], dict[str, Any]]:
    """(requirements, extra raw settings) for a template."""
    if template == "data-analysis":
        return ["numpy", "pandas", "matplotlib"], {
            "files": {"include": ["*.py", "data/"], "exclude": []},
            "repl": {"startup-script": "startup.py", "auto-open": ["analysis.py"]},
        }
    if template == "package":
        return [], {
            "packages": {"local": ["."]},
            "files": {"include": ["examples/"], "exclude": []},
            "repl": {"auto-open": ["examples/example.py"]},
        }
    return [], {}


def _gitignore(root: Path, entry: str) -> None:
    path = root / ".gitignore"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    if entry in lines or entry.rstrip("/") in lines:
        return
    prefix = "" if not lines or lines[-1] == "" else "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(f"{prefix}# pyodidarian build output\n{entry}\n")
    _ui.info(f"Added {entry} to .gitignore")


def _detection_lock():
    from pyodidarian import engine

    try:
        return engine.load_lock(engine.default_version())
    except PyodidarianError as err:
        _ui.warning(f"{err}; import names were mapped without the Pyodide lock")
        return None


def _report_detected(requirements: Sequence[str], sources: Mapping[str, str], root: Path) -> None:
    """Tell the user what detection found, and warn about packages Pyodide cannot install."""
    if not requirements:
        return
    listed = ", ".join(f"{r} ({sources.get(r, 'detected')})" for r in requirements)
    _ui.info(f"Detected {len(requirements)} package(s): {listed}")
    from pyodidarian.inventory import inventory_rows

    for row in inventory_rows(requirements, load_config(root)):
        if row.status == "unavailable":
            name = Requirement(row.requirement).name
            _ui.warning(
                f"{row.requirement} cannot be installed in Pyodide ({row.detail.splitlines()[0]}); "
                f"`pyodidarian withdraw-package {name}` removes it"
            )


def catalog(
    path: PathLike = ".",
    template: Template = "minimal",
    packages: Iterable[str] | None = None,
    detect: bool = True,
) -> Path:
    """Start a collection in ``path`` (created if needed) and return its root.

    Templates: ``minimal`` (config only: a bare REPL), ``data-analysis`` (``analysis.py``,
    ``startup.py``, ``data/``; numpy, pandas, matplotlib) and ``package`` (showcase the
    package in ``path``: ``packages.local: [.]`` plus ``examples/``). With ``detect=True``
    an existing directory is scanned for requirements and file patterns; data files are
    included at the root only (``/*.csv``), and root JSON files are named but left out,
    since they are as often keys or tool settings as data. ``packages`` are
    added on top of the template's and the detected ones. Detected requirements are listed
    by name in ``packages.requirements``, without version pins: a pinned
    ``requirements.txt`` (pip freeze, pip-compile, uv export) names desktop builds that
    Pyodide does not have. ``packages.requirements-file`` is never set here; a user who
    wants the file used as written opts in with ``settings_set``. A ``requirements.txt``
    line detection cannot use (``-e .``, ``--index-url``) is skipped with a warning.

    The ``package`` template bundles only ``examples/`` and adds only what the examples
    import: the package itself reaches the site as the wheel built from ``.``, with its
    dependencies in that wheel's metadata. Copying its sources in as files would shadow the
    installed wheel (the mount point comes first on ``sys.path``).
    """
    from pyodidarian import detect as detection

    if template not in TEMPLATES:
        raise ConfigError(f"template must be one of {', '.join(TEMPLATES)}, not {template!r}")
    extra = [packages] if isinstance(packages, str) else list(packages or [])
    for text in extra:
        try:
            Requirement(text)
        except InvalidRequirement as err:
            raise ConfigError(f"{text!r} is not a valid requirement: {err}") from None
    root = Path(path).resolve()
    if root.exists() and not root.is_dir():
        raise FilesError(f"{root} exists and is not a directory")
    if is_collection(root):
        raise ConfigError(f"{root} is already a pyodidarian collection ({CONFIG_NAME} exists)")
    outer = collection_root(root.parent) if root.parent != root else None
    if outer is not None:
        _ui.warning(
            f"{root} is inside the collection {outer}; commands run below it will "
            "use the nearest _pyodidarian.yml"
        )
    existed = root.is_dir() and any(root.iterdir())
    root.mkdir(parents=True, exist_ok=True)

    detected: list[str] = []
    sources: dict[str, str] = {}
    patterns: list[str] = []
    left_out: list[str] = []
    if detect and existed:
        lock = _detection_lock() if detection.source_files(root) else None
        # The package template adds only what its examples import: the package's own
        # dependencies reach the resolver through the built wheel's Requires-Dist.
        under = "examples/" if template == "package" else None
        found = detection.detect_requirements(root, lock, imports_under=under)
        detected, sources = list(found.requirements), dict(found.sources)
        patterns = detection.detect_file_patterns(root)
        left_out = detection.detect_left_out_files(root)

    if template == "package":
        patterns, left_out = [], []

    made = _copy_template(template, root)
    template_requirements, settings = _template_settings(template)
    raw = default_raw(root.name)
    for key, value in settings.items():
        raw.setdefault(key, {}).update(value)
    raw["packages"]["requirements"] = _merge_requirements(template_requirements, extra, detected)
    include = list(raw["files"].get("include", []))
    raw["files"]["include"] = include + [p for p in patterns if p not in include]
    config = write_config(raw, root / CONFIG_NAME)
    _gitignore(root, f"{config.build.output_dir}/")
    _ui.success(f"Created {CONFIG_NAME} in {root} (template: {template})")
    if made:
        _ui.info(f"Added {', '.join(made)}")
    if patterns:
        _ui.info(f"Included files matching {', '.join(patterns)}")
    if left_out:
        _ui.info(
            f"Not included: {', '.join(left_out)} (a JSON file can hold keys or a tool's "
            "settings; add the ones the site needs with `pyodidarian acquire-file`)"
        )
    if any(sources.get(r) == "requirements.txt" for r in detected):
        _ui.info(
            "Listed the packages in requirements.txt by name, without version pins; to use "
            "the file as written, run `pyodidarian settings-set "
            "packages.requirements-file=requirements.txt`"
        )
    _report_detected(detected, sources, root)
    where = "" if root == Path.cwd().resolve() else f"cd {root} && "
    _ui.info(f"Next: {where}pyodidarian bind, then pyodidarian reading-room")
    return root


# --------------------------------------------------------------------------- examples
def _examples() -> dict[str, Path]:
    base = _PACKAGE_DIR / "examples"
    return {p.name: p for p in sorted(base.iterdir()) if p.is_dir() and (p / CONFIG_NAME).is_file()}


def collection_example(name: str, dest: PathLike | None = None) -> Path:
    """Copy the included example ``name`` into ``dest`` (default: a new temporary directory)
    and return the copy's root, so examples are never built inside the installed package."""
    examples = _examples()
    if name not in examples:
        raise ConfigError(f"there is no example named {name!r}; available: {', '.join(examples)}")
    if dest is None:
        target = Path(tempfile.mkdtemp(prefix="pyodidarian-example-")) / name
    else:
        target = Path(dest)
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise FilesError(f"{target} already exists and is not an empty directory")
    shutil.copytree(
        examples[name],
        target,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "_site", "*.pyc"),
    )
    _ui.success(f"Copied the {name} example to {target}")
    return target.resolve()
