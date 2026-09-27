"""Find the packages a directory of Python code needs.

Three sources, merged in this order: ``requirements.txt``, ``pyproject.toml``
``[project].dependencies``, and an AST scan of ``import`` statements in ``.py`` files and
notebooks. The scan skips the standard library (``sys.stdlib_module_names`` plus modules
newer than the host Python), Pyodide's built-in modules, local modules, relative imports,
imports guarded by ``try/except ImportError`` or ``if TYPE_CHECKING``, and pyodidarian's
own tooling. Import names map to package names through the Pyodide lock's ``imports``
field, then a short table of well-known mismatches. The result is requirement names, as the
spec says: version specifiers are dropped (see :class:`Detected`).
"""

from __future__ import annotations

import ast
import codecs
import importlib.util
import os
import re
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from pyodidarian import _ui
from pyodidarian.errors import ConfigError
from pyodidarian.files import ALWAYS_EXCLUDED_DIRS, notebook_to_py
from pyodidarian.resolver.pyodide_lock import PyodideLock

IMPORT_TO_PACKAGE = {
    "sklearn": "scikit-learn",
    "PIL": "pillow",
    "yaml": "pyyaml",
    "cv2": "opencv-python",
    "bs4": "beautifulsoup4",
    "dateutil": "python-dateutil",
}
# Standard-library modules newer than Python 3.11 (the oldest host pyodidarian runs on).
NEWER_STDLIB = frozenset({"annotationlib", "compression"})
# Modules every Pyodide runtime provides without a package.
PYODIDE_BUILTINS = frozenset({"js", "pyodide", "pyodide_js", "_pyodide"})
# Never add these: build and test tooling, and micropip (the runtime loads it itself).
TOOLING = frozenset(
    {"pyodidarian", "pip", "setuptools", "wheel", "build", "hatchling", "pytest", "micropip"}
)
_REQUIREMENT_OPTION = re.compile(r"^(?:-r\s*|--requirement(?:\s+|=))(?P<target>\S.*)$")
# Byte-order marks and the codecs they select, as pip reads requirements files. UTF-32 comes
# first: its little-endian mark starts with UTF-16's.
_BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


@dataclass(frozen=True)
class Detected:
    """Requirement names found in ``root``, with where each came from.

    Each entry is a canonical name with its extras and marker but no version specifier
    (``requests[socks]; python_version >= "3.10"``): a pin from ``pip freeze`` or
    ``uv export`` names a desktop build, which the Pyodide distribution or a pure wheel
    replaces.
    """

    requirements: tuple[str, ...]
    sources: dict[str, str]  # requirement -> "requirements.txt" | "pyproject.toml" | file path


def unpinned(req: Requirement) -> str:
    """``Requests[socks]>=2.31; python_version >= "3.10"`` ->
    ``requests[socks]; python_version >= "3.10"``."""
    extras = f"[{','.join(sorted(req.extras))}]" if req.extras else ""
    marker = f"; {req.marker}" if req.marker else ""
    return f"{canonicalize_name(req.name)}{extras}{marker}"


def _decode(data: bytes) -> str:
    """A requirements file's text: a UTF-32, UTF-16 or UTF-8 byte-order mark picks the codec,
    as in pip (Windows PowerShell 5.1 writes ``pip freeze > requirements.txt`` as UTF-16 LE
    with a mark); without one the file is UTF-8."""
    for bom, codec in _BOMS:
        if data.startswith(bom):
            return data.decode(codec)
    return data.decode("utf-8")


def parse_requirements_file(
    path: Path, *, strict: bool = True, _seen: frozenset[Path] = frozenset()
) -> list[str]:
    """PEP 508 lines from a pip requirements file.

    Comments, blank lines, line continuations and ``--hash`` options (pip-compile / uv
    export output) are handled; ``-r other.txt`` is followed. UTF-8 is read, and UTF-16 or
    UTF-32 with a byte-order mark. Other options raise :class:`ConfigError` naming the line
    and the pyodidarian setting to use instead, and so does a file in another encoding.
    With ``strict=False`` (``catalog()``'s detection) each such line, an invalid or
    direct-URL requirement, a missing ``-r`` file or an unreadable encoding is a warning and
    is skipped, so the ``-e .`` line ``uv export`` writes does not hide the rest of the file.
    """
    path = Path(path)
    if path.resolve() in _seen:
        return []
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise ConfigError(f"requirements file {path} does not exist") from None

    def problem(message: str) -> None:
        if strict:
            raise ConfigError(message)
        _ui.warning(f"{message}; skipped")

    try:
        text = _decode(data)
    except UnicodeDecodeError as err:
        problem(f"{path.name} is not UTF-8 or UTF-16 text (byte {err.start}); save it as UTF-8")
        return []
    joined: list[tuple[int, str]] = []
    buffer, start = "", 0
    for number, raw in enumerate(text.splitlines(), start=1):
        if not buffer:
            start = number
        line = raw.split(" #", 1)[0].rstrip() if " #" in raw else raw.rstrip()
        if line.lstrip().startswith("#"):
            line = ""
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        joined.append((start, (buffer + line).strip()))
        buffer = ""
    if buffer.strip():
        joined.append((start, buffer.strip()))
    out: list[str] = []
    for number, line in joined:
        if not line:
            continue
        nested = _REQUIREMENT_OPTION.match(line)
        if nested:
            target = (path.parent / nested.group("target").strip()).resolve()
            if not strict and not target.is_file():
                problem(f"{path.name} line {number}: requirements file {target} does not exist")
                continue
            out.extend(
                parse_requirements_file(target, strict=strict, _seen=_seen | {path.resolve()})
            )
            continue
        if line.startswith("-"):
            hint = {
                "--index-url": "packages.index-urls",
                "-i": "packages.index-urls",
                "--extra-index-url": "packages.index-urls",
                "-e": "packages.local or packages.github",
                "--editable": "packages.local or packages.github",
            }.get(line.split()[0].split("=")[0], "the matching pyodidarian setting")
            problem(
                f"{path.name} line {number}: pip option {line.split()[0]!r} is not supported "
                f"here; use {hint}"
            )
            continue
        requirement = line.split(" --", 1)[0].strip()  # drop trailing --hash=... options
        try:
            req: Requirement | None = Requirement(requirement)
            reason = ""
        except InvalidRequirement as err:
            req, reason = None, str(err)
        if req is None:
            problem(
                f"{path.name} line {number}: {requirement!r} is not a valid requirement ({reason})"
            )
        elif req.url:
            problem(
                f"{path.name} line {number}: direct URL requirements are not supported; use "
                "packages.local or packages.github"
            )
        else:
            out.append(str(req))
    return out


def pyproject_dependencies(path: Path) -> list[str]:
    """``[project].dependencies`` of a ``pyproject.toml`` (empty when absent, or when the
    file is not TOML, which is UTF-8 by definition)."""
    try:
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return []
    deps = data.get("project", {}).get("dependencies", [])
    return [d for d in deps if isinstance(d, str)]


class _ImportVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.modules: list[str] = []

    def _guarded_try(self, node: ast.Try) -> bool:
        for handler in node.handlers:
            names = []
            if isinstance(handler.type, ast.Name):
                names = [handler.type.id]
            elif isinstance(handler.type, ast.Tuple):
                names = [e.id for e in handler.type.elts if isinstance(e, ast.Name)]
            if {"ImportError", "ModuleNotFoundError"} & set(names):
                return True
        return False

    def visit_Try(self, node: ast.Try) -> None:
        if self._guarded_try(node):
            for stmt in (*node.handlers, *node.orelse, *node.finalbody):
                self.visit(stmt)
            return
        self.generic_visit(node)

    def visit_If(self, node: ast.If) -> None:
        test = node.test
        name = test.id if isinstance(test, ast.Name) else getattr(test, "attr", None)
        if name == "TYPE_CHECKING":
            for stmt in node.orelse:
                self.visit(stmt)
            return
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        self.modules.extend(alias.name.split(".")[0] for alias in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level == 0 and node.module:
            self.modules.append(node.module.split(".")[0])


def scan_imports(source: str, *, name: str = "<file>") -> list[str]:
    """Top-level module names imported by ``source``. A file that does not parse is skipped
    with a warning (its imports are not detected)."""
    try:
        tree = ast.parse(source, filename=name)
    except SyntaxError as err:
        _ui.warning(f"could not parse {name} (line {err.lineno}); its imports were not scanned")
        return []
    visitor = _ImportVisitor()
    visitor.visit(tree)
    return visitor.modules


def source_files(root: Path) -> list[Path]:
    """``.py`` and ``.ipynb`` files, skipping VCS, tooling, dot and environment directories."""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in ALWAYS_EXCLUDED_DIRS
            and not d.startswith(".")
            and d != "_site"
            and not (here / d / "pyvenv.cfg").is_file()
            and not (here / d / "conda-meta").is_dir()
        )
        out.extend(here / f for f in sorted(filenames) if f.endswith((".py", ".ipynb")))
    return out


def _local_modules(root: Path, files: Iterable[Path]) -> set[str]:
    names = set()
    for f in files:
        if f.suffix != ".py":
            continue  # a notebook cannot be imported, so its name hides no package
        rel = f.relative_to(root)
        names.add(rel.parts[0] if len(rel.parts) > 1 else rel.stem)
        names.add(f.stem)
    src = root / "src"
    if src.is_dir():
        names.update(p.name for p in src.iterdir() if p.is_dir())
    return names


def package_for_import(module: str, lock: PyodideLock | None) -> str:
    """The package that provides ``module``: the Pyodide lock first, then the known
    mismatches, else the module name itself (canonicalised)."""
    if lock is not None:
        owner = lock.import_map().get(module)
        if owner:
            return owner
    return str(canonicalize_name(IMPORT_TO_PACKAGE.get(module, module)))


def detect_requirements(
    root: Path, lock: PyodideLock | None = None, *, imports_under: str | None = None
) -> Detected:
    """Requirement names for the code in ``root`` (first source wins for a name; see
    :class:`Detected`). Lines of ``requirements.txt`` it cannot use are skipped with a
    warning. With ``imports_under`` (a POSIX prefix such as ``"examples/"``) only the
    imports of files under it are collected: ``requirements.txt`` and ``pyproject.toml``
    are not read, and local modules still come from every file in ``root``."""
    root = Path(root)
    found: dict[str, str] = {}
    sources: dict[str, str] = {}

    def add(requirement: str, source: str) -> None:
        try:
            req = Requirement(requirement)
        except InvalidRequirement:
            _ui.warning(f"{source}: {requirement!r} is not a package name; skipped")
            return
        name = canonicalize_name(req.name)
        if name in TOOLING or name in found:
            return
        found[name] = unpinned(req)
        sources[found[name]] = source

    if imports_under is None and (root / "requirements.txt").is_file():
        for r in parse_requirements_file(root / "requirements.txt", strict=False):
            add(r, "requirements.txt")
    if imports_under is None and (root / "pyproject.toml").is_file():
        for r in pyproject_dependencies(root / "pyproject.toml"):
            add(r, "pyproject.toml")
    files = source_files(root)
    local = _local_modules(root, files)
    stdlib = set(sys.stdlib_module_names) | NEWER_STDLIB | PYODIDE_BUILTINS | {"__future__"}
    for f in files:
        rel = f.relative_to(root).as_posix()
        if imports_under is not None and not rel.startswith(imports_under):
            continue
        raw = f.read_bytes()
        try:
            source = (
                notebook_to_py(raw, name=rel)
                if f.suffix == ".ipynb"
                else importlib.util.decode_source(raw)  # BOM, coding cookie, newlines
            )
        except Exception as err:  # unreadable notebook or bad encoding
            _ui.warning(f"could not read {rel} ({err}); its imports were not scanned")
            continue
        for module in scan_imports(source, name=rel):
            if module in stdlib or module in local or module in TOOLING or module.startswith("_"):
                continue  # a leading underscore is a private or extension module, not a package
            add(package_for_import(module, lock), rel)
    return Detected(tuple(found.values()), sources)


DATA_EXTENSIONS = (".csv", ".tsv", ".parquet", ".xlsx")
# Never included by pattern: at a project's root a JSON file is as often a key or a tool's
# settings (credentials.json, token.json, package.json, tsconfig.json) as it is data.
LEFT_OUT_EXTENSIONS = (".json",)
COMMON_DIRS = ("data", "notebooks", "scripts", "examples")


def _root_entries(root: Path) -> list[Path]:
    return [p for p in Path(root).iterdir() if not p.name.startswith(".")]


def detect_file_patterns(root: Path) -> list[str]:
    """``files.include`` patterns for an existing directory: ``*.py`` / ``*.ipynb`` when the
    root has such files, well-known directories, and root-level data files by extension.

    Data patterns are anchored at the root (``/*.csv``), since only the root was looked at:
    an unanchored ``*.csv`` would also publish ``private/customers.csv``. ``*.py`` stays
    unanchored, because root scripts import modules from the directories below them.
    """
    root = Path(root)
    entries = _root_entries(root)
    names = {p.name for p in entries}
    patterns: list[str] = []
    if any(p.suffix == ".py" and p.is_file() for p in entries):
        patterns.append("*.py")
    if any(p.suffix == ".ipynb" and p.is_file() for p in entries):
        patterns.append("*.ipynb")
    patterns += [f"{d}/" for d in COMMON_DIRS if d in names and (root / d).is_dir()]
    for ext in DATA_EXTENSIONS:
        if any(p.suffix == ext and p.is_file() for p in entries):
            patterns.append(f"/*{ext}")
    return patterns


def detect_left_out_files(root: Path) -> list[str]:
    """Root-level files that look like data but that :func:`detect_file_patterns` leaves out
    on purpose (see ``LEFT_OUT_EXTENSIONS``), so ``catalog()`` can name them."""
    return sorted(
        p.name for p in _root_entries(root) if p.suffix in LEFT_OUT_EXTENSIONS and p.is_file()
    )
