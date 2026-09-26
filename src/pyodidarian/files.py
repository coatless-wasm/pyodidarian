"""Which files a collection bundles, and notebook conversion.

Patterns in ``files.include`` / ``files.exclude`` are gitignore-style, matched against
root-relative POSIX paths:

* a pattern with no ``/`` (other than a trailing one) matches at any depth (``*.py``);
  a pattern with a ``/`` is anchored at the collection root (``data/*.csv``);
* ``*`` and ``?`` stop at ``/``; ``**`` crosses directories; ``[abc]`` and ``{a,b}`` work;
* a pattern matching a directory takes everything inside it; a trailing ``/`` means
  "this directory's contents, recursively".

Include wildcards never match a name that starts with ``.`` unless the pattern spells the dot
(``.streamlit/``), so ``include: ["*"]`` does not publish ``.env`` or ``.git``. Always
excluded: the output directory and leftover ``<output>.tmp-*`` builds, ``.git/``,
``__pycache__/``, ``.venv/``, ``node_modules/``, any directory holding ``pyvenv.cfg`` or
``conda-meta/`` (a virtual environment under another name), any directory holding the build
marker ``.pyodidarian-build`` (a site built before ``build.output-dir`` changed, or a mirror),
``_pyodidarian.yml`` and the lock.
"""

from __future__ import annotations

import ast
import json
import os
import re
import warnings
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from pyodidarian import _ui
from pyodidarian.collection import PathLike, require_root
from pyodidarian.config import (
    CONFIG_NAME,
    LOCK_NAME,
    Config,
    emit_warnings,
    load_config,
    read_raw,
    write_config,
)
from pyodidarian.errors import FilesError

ALWAYS_EXCLUDED_DIRS = frozenset({".git", "__pycache__", ".venv", "node_modules"})
GLOB_CHARS = frozenset("*?[{")
# Every site and mirror pyodidarian writes holds this file (P6b's _output.MARKER).
BUILD_MARKER = ".pyodidarian-build"


# --------------------------------------------------------------------------- patterns
def expand_braces(pattern: str) -> list[str]:
    """``'*.{csv,json}'`` -> ``['*.csv', '*.json']``; nested braces expand too."""
    depth = 0
    start = -1
    for i, ch in enumerate(pattern):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                body = pattern[start + 1 : i]
                options, level, current = [], 0, ""
                for c in body:
                    if c == "," and level == 0:
                        options.append(current)
                        current = ""
                        continue
                    level += c == "{"
                    level -= c == "}"
                    current += c
                options.append(current)
                if len(options) == 1:
                    continue  # "{x}" is literal
                head, tail = pattern[:start], pattern[i + 1 :]
                return [out for opt in options for out in expand_braces(head + opt + tail)]
    return [pattern]


def _segment_regex(segment: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(segment):
        ch = segment[i]
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        elif ch == "[":
            end = segment.find("]", i + 2 if segment[i + 1 : i + 2] in ("!", "^") else i + 1)
            if end == -1:
                out.append(re.escape(ch))
            else:
                body = segment[i + 1 : end]
                if body[:1] in ("!", "^"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = end
        else:
            out.append(re.escape(ch))
        i += 1
    return "".join(out)


@dataclass(frozen=True)
class _Compiled:
    regex: re.Pattern[str]
    dir_only: bool
    explicit_dot: bool  # some segment of the pattern itself starts with "."


def _compile(pattern: str) -> _Compiled:
    p = pattern.strip()
    while p.startswith("./"):
        p = p[2:]
    dir_only = p.endswith("/")
    p = p.rstrip("/")
    anchored = "/" in p
    p = p.lstrip("/")
    segments = p.split("/") if p else []
    explicit_dot = any(seg.startswith(".") and seg not in (".", "..") for seg in segments)
    if not anchored:
        segments = ["**", *segments]
    parts: list[str] = []
    for i, seg in enumerate(segments):
        last = i == len(segments) - 1
        if seg == "**":
            parts.append(".*" if last else "(?:[^/]*/)*")
        else:
            parts.append(_segment_regex(seg) + ("" if last else "/"))
    return _Compiled(re.compile("^" + "".join(parts) + "$"), dir_only, explicit_dot)


class PathMatcher:
    """Compiled include or exclude patterns. ``matches(rel)`` tests a root-relative POSIX
    file path; a pattern that matches one of its parent directories matches it too.

    With ``hide_dots=True`` (include patterns), a path with any segment starting with ``.``
    matches only a pattern that itself spells a dot segment.
    """

    def __init__(self, patterns: Iterable[str], *, hide_dots: bool) -> None:
        self.patterns = tuple(patterns)
        self.hide_dots = hide_dots
        self._compiled = [
            (original, _compile(expanded))
            for original in self.patterns
            for expanded in expand_braces(original)
        ]

    def _matching(self, rel: str) -> Iterator[str]:
        """Every original pattern matching ``rel``, in order."""
        parts = rel.split("/")
        dotted = any(part.startswith(".") for part in parts)
        for original, c in self._compiled:
            if self.hide_dots and dotted and not c.explicit_dot:
                continue
            if (not c.dir_only and c.regex.match(rel)) or any(
                c.regex.match("/".join(parts[:n])) for n in range(1, len(parts))
            ):
                yield original

    def matching_pattern(self, rel: str) -> str | None:
        """The first pattern that matches ``rel``, or None."""
        return next(self._matching(rel), None)

    def matching_patterns(self, rel: str) -> tuple[str, ...]:
        """Every pattern that matches ``rel``, in the order given, each once."""
        return tuple(dict.fromkeys(self._matching(rel)))

    def matches(self, rel: str) -> bool:
        return self.matching_pattern(rel) is not None


# --------------------------------------------------------------------------- selection
@dataclass(frozen=True)
class IncludedFile:
    """One file the site bundles. ``name`` is its root-relative POSIX path in the site;
    for a notebook it is the converted ``.py`` name and ``notebook`` is True."""

    source: Path
    name: str
    notebook: bool = False


@dataclass(frozen=True)
class FileSelection:
    files: tuple[IncludedFile, ...]
    # Include patterns that match no candidate file. A file an earlier pattern already
    # includes, or one files.exclude leaves out, still counts as a match.
    unmatched: tuple[str, ...]


def _is_environment(directory: Path) -> bool:
    return (directory / "pyvenv.cfg").is_file() or (directory / "conda-meta").is_dir()


def _is_build(directory: Path) -> bool:
    """A site or mirror pyodidarian wrote, wherever ``build.output-dir`` pointed then."""
    return (directory / BUILD_MARKER).is_file()


def excluded_dirs(config: Config) -> tuple[str, ...]:
    """The output directory as a root-relative POSIX path, when it lies inside the root."""
    raw = config.build.output_dir.replace("\\", "/")
    out = Path(raw) if Path(raw).is_absolute() else config.root / raw
    try:
        rel = out.resolve().relative_to(config.root.resolve()).as_posix()
    except ValueError:
        return ()
    return () if rel in ("", ".") else (rel,)


def walk_files(config: Config) -> list[str]:
    """Every candidate file under the root as a sorted list of root-relative POSIX paths,
    with the always-excluded directories and files pruned."""
    root = config.root
    skip = set(excluded_dirs(config))
    tmp_prefixes = {(str(PurePosixPath(d).parent), PurePosixPath(d).name + ".tmp-") for d in skip}
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        keep = []
        for d in sorted(dirnames):
            rel = f"{rel_dir}/{d}" if rel_dir else d
            if d in ALWAYS_EXCLUDED_DIRS or rel in skip:
                continue
            if any(
                (rel_dir or ".") == parent and d.startswith(prefix)
                for parent, prefix in tmp_prefixes
            ):
                continue
            if _is_environment(Path(dirpath) / d) or _is_build(Path(dirpath) / d):
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in sorted(filenames):
            rel = f"{rel_dir}/{f}" if rel_dir else f
            if rel in (CONFIG_NAME, LOCK_NAME):
                continue
            found.append(rel)
    return sorted(found)


def converted_name(rel: str) -> str:
    """``'notebooks/a.ipynb'`` -> ``'notebooks/a.py'``."""
    return rel[: -len(".ipynb")] + ".py" if rel.endswith(".ipynb") else rel


def select_files(config: Config) -> FileSelection:
    """Apply include/exclude to the collection. Raises :class:`FilesError` when a matched
    file resolves outside the collection (a symlink) or when a notebook's ``.py`` name
    collides with another included file."""
    include = PathMatcher(config.files.include, hide_dots=True)
    exclude = PathMatcher(config.files.exclude, hide_dots=False)
    root = config.root
    real_root = root.resolve()
    used: set[str] = set()
    chosen: list[str] = []
    outside: list[str] = []
    for rel in walk_files(config):
        patterns = include.matching_patterns(rel)
        used.update(patterns)
        if not patterns or exclude.matches(rel):
            continue
        if not (root / rel).resolve().is_relative_to(real_root):
            outside.append(rel)
            continue
        chosen.append(rel)
    if outside:
        raise FilesError(
            "these files resolve outside the collection (symlinks) and cannot be bundled: "
            + ", ".join(outside)
            + "; add them to files.exclude or copy them into the collection"
        )
    names: dict[str, str] = {}
    files: list[IncludedFile] = []
    for rel in chosen:
        name = converted_name(rel)
        if name in names:
            notebook, other = (rel, names[name]) if rel.endswith(".ipynb") else (names[name], rel)
            raise FilesError(
                f"{notebook} converts to {name}, which is also included as {other}; "
                "rename one of them or exclude one"
            )
        names[name] = rel
        files.append(IncludedFile(root / rel, name, notebook=rel.endswith(".ipynb")))
    unmatched = tuple(p for p in config.files.include if p not in used)
    return FileSelection(tuple(sorted(files, key=lambda f: f.name)), unmatched)


# --------------------------------------------------------------------------- notebooks
_PY_CELL_MAGICS = frozenset({"time", "timeit", "capture", "prun"})
_MAGIC_NOTE = "  # IPython magic, commented out by pyodidarian"
# IPython help: name?, name??, ?name, ??name (dotted names; * wildcards as in np.*load*?).
_HELP_RE = re.compile(r"^(?:\?{1,2}[A-Za-z_*][\w.*]*|[A-Za-z_*][\w.*]*\?{1,2})$")
# A magic's or shell escape's output assigned to names: files = !ls, t = %timeit -o f()
_MAGIC_ASSIGN_RE = re.compile(r"^[A-Za-z_][\w.]*(?:\s*,\s*[A-Za-z_][\w.]*)*\s*=\s*[%!]")


@dataclass
class _Scan:
    """Where a cell's scan stands at the start of a line."""

    depth: int = 0  # open brackets
    quote: str | None = None  # the delimiter of an open string
    continued: bool = False  # the previous line ended with a backslash

    @property
    def at_statement_start(self) -> bool:
        return self.depth == 0 and self.quote is None and not self.continued


def _scan_line(line: str, scan: _Scan) -> int:
    """Advance ``scan`` past ``line``; return where its comment starts (``len(line)``
    when it has none). Tracks brackets, strings (triple-quoted ones across lines) and
    backslash continuations, which is all it takes to tell a line that starts a
    statement from one that continues an expression."""
    depth, quote, i, comment = scan.depth, scan.quote, 0, len(line)
    while i < len(line):
        ch = line[i]
        if quote is not None:
            if ch == "\\":
                i += 2
            elif line.startswith(quote, i):
                i += len(quote)
                quote = None
            else:
                i += 1
            continue
        if ch == "#":
            comment = i
            break
        if ch in "'\"":
            quote = line[i : i + 3] if line[i : i + 3] in ("'''", '"""') else ch
            i += len(quote)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(depth - 1, 0)
        i += 1
    backslash = line[:comment].rstrip().endswith("\\")
    if quote is not None and len(quote) == 1 and not backslash:
        quote = None  # a one-line string cannot run past its line
    scan.depth, scan.quote = depth, quote
    scan.continued = quote is None and backslash
    return comment


def _is_magic(line: str) -> bool:
    """``line`` starts a statement: is it a magic, a shell escape or a help request?"""
    stripped = line.strip()
    if stripped.startswith(("%", "!")):
        return True
    code = line[: _scan_line(line, _Scan())].strip()  # help is judged without the comment
    return bool(_HELP_RE.match(code) or _MAGIC_ASSIGN_RE.match(code))


def _parses(text: str) -> bool:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # e.g. SyntaxWarning for "\d" on Python 3.12+
        try:
            ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            return False
    return True


def _comment_magics(lines: list[str]) -> list[str]:
    """Comment out the magics, shell escapes and help requests in a cell's lines.

    Only a line that starts a statement can be one: never a line inside brackets or a
    string, or after a backslash. An indented one becomes ``pass`` so its block still
    compiles; a magic continued with a backslash is commented through its last line.
    """
    out: list[str] = []
    scan = _Scan()
    in_magic = False
    for line in lines:
        if in_magic:
            out.append(f"# {line}")
            in_magic = line.rstrip().endswith("\\")
            continue
        stripped = line.lstrip()
        starts = bool(stripped) and scan.at_statement_start and not stripped.startswith("#")
        if starts and _is_magic(line):
            indent = line[: len(line) - len(stripped)]
            out.append(f"{indent}pass  # {stripped}" if indent else f"# {line}")
            out[-1] += _MAGIC_NOTE
            in_magic = line.rstrip().endswith("\\")
            continue
        _scan_line(line, scan)
        out.append(line)
    return out


def _source(cell: dict) -> str:
    src = cell.get("source", "")
    return "".join(src) if isinstance(src, list) else str(src)


def notebook_to_py(data: bytes | str, *, name: str = "notebook.ipynb") -> str:
    """Convert a Jupyter notebook to a percent-format ``.py`` file.

    Code cells become ``# %%`` blocks; markdown cells become ``# %% [markdown]`` blocks with
    every line commented; raw cells and outputs are dropped. A code cell that is valid
    Python is copied unchanged. In any other cell, IPython magics, shell escapes and help
    requests (``name?``) are commented out with a note, and a non-Python cell magic such as
    ``%%bash`` comments the whole cell. Raises :class:`FilesError` for a file that is not a
    notebook.
    """
    try:
        nb = json.loads(data)
        cells = nb["cells"]
        if not isinstance(cells, list):
            raise TypeError("cells is not a list")
    except (ValueError, KeyError, TypeError) as err:
        raise FilesError(f"{name} is not a Jupyter notebook ({err})") from None
    blocks: list[str] = [f"# Converted by pyodidarian from {name}"]
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        kind = cell.get("cell_type")
        text = _source(cell).rstrip("\n")
        if kind == "markdown":
            body = "\n".join(f"# {ln}".rstrip() for ln in text.splitlines())
            blocks.append("# %% [markdown]" + ("\n" + body if body else ""))
        elif kind == "code":
            lines = text.splitlines()
            first = lines[0].strip() if lines else ""
            if first.startswith("%%") and first[2:].split(" ")[0] not in _PY_CELL_MAGICS:
                body_lines = [f"# {ln}".rstrip() for ln in lines]
                body_lines[0] += _MAGIC_NOTE
            elif _parses(text):
                body_lines = lines
            else:
                body_lines = _comment_magics(lines)
            blocks.append("# %%" + ("\n" + "\n".join(body_lines) if body_lines else ""))
    return "\n\n".join(blocks) + "\n"


# --------------------------------------------------------------------------- public API
@dataclass(frozen=True)
class CollectionFiles:
    """What ``collection_files()`` returns: the configured patterns and what they match."""

    include: tuple[str, ...]
    exclude: tuple[str, ...]
    mount_point: str
    files: tuple[str, ...]
    unmatched: tuple[str, ...]

    def __repr__(self) -> str:
        shown = ", ".join(self.files[:5]) + (", …" if len(self.files) > 5 else "")
        return (
            f"CollectionFiles({len(self.files)} files [{shown}], include={list(self.include)}, "
            f"exclude={list(self.exclude)}, mount_point={self.mount_point!r}"
            + (f", unmatched={list(self.unmatched)}" if self.unmatched else "")
            + ")"
        )


def collection_files(path: PathLike = ".") -> CollectionFiles:
    """The include/exclude patterns and the files they select (notebooks by ``.py`` name)."""
    config = load_config(require_root(path))
    emit_warnings(config)
    selection = select_files(config)
    return CollectionFiles(
        include=config.files.include,
        exclude=config.files.exclude,
        mount_point=config.files.mount_point,
        files=tuple(f.name for f in selection.files),
        unmatched=selection.unmatched,
    )


def _as_list(paths: PathLike | Iterable[PathLike]) -> list[str]:
    items = [paths] if isinstance(paths, (str, os.PathLike)) else list(paths)
    return [os.fspath(p) for p in items]


def _entry(text: str) -> str:
    """Normalise a user-typed path: forward slashes, no leading ``./``."""
    t = text.replace(os.sep, "/") if os.sep != "/" else text
    while t.startswith("./"):
        t = t[2:]
    return t


def _check_new_entry(config: Config, text: str) -> str:
    """Validate one ``acquire_file`` argument; return the entry to store."""
    root = config.root
    real_root = root.resolve()
    entry = _entry(text)
    if Path(entry).is_absolute():
        try:
            entry = Path(entry).resolve().relative_to(real_root).as_posix()
        except ValueError:
            raise FilesError(f"{text} is outside the collection ({root})") from None
    if any(ch in entry for ch in GLOB_CHARS):
        probe = replace(config, files=replace(config.files, include=(entry,), exclude=()))
        if not select_files(probe).files:
            raise FilesError(f"{text} matches no files in the collection")
        return entry
    target = root / entry
    if not target.exists():
        raise FilesError(f"{text} does not exist in the collection ({root})")
    if not target.resolve().is_relative_to(real_root):
        raise FilesError(f"{text} resolves outside the collection ({root})")
    rel = target.resolve().relative_to(real_root).as_posix()
    if rel == ".":
        raise FilesError("to include everything, acquire '*' rather than the collection root")
    parts = rel.split("/")
    if (
        any(p in ALWAYS_EXCLUDED_DIRS for p in parts)
        or rel in (CONFIG_NAME, LOCK_NAME)
        or any(rel == d or rel.startswith(d + "/") for d in excluded_dirs(config))
    ):
        raise FilesError(f"{text} is always excluded from the site (output, VCS or tooling)")
    return rel + "/" if target.is_dir() else rel


def acquire_file(paths: PathLike | Iterable[PathLike], path: PathLike = ".") -> Config:
    """Add files, directories or glob patterns (relative to the collection root) to
    ``files.include``. Every entry must exist inside the collection, and every pattern must
    match at least one file; otherwise nothing is changed."""
    root = require_root(path)
    config = load_config(root)
    emit_warnings(config)
    problems: list[str] = []
    entries: list[str] = []
    for text in _as_list(paths):
        try:
            entries.append(_check_new_entry(config, text))
        except FilesError as err:
            problems.append(str(err))
    if problems:
        raise FilesError("; ".join(problems) + "; nothing was changed")
    exclude = PathMatcher(config.files.exclude, hide_dots=False)
    current = list(config.files.include)
    added: list[str] = []
    for entry in entries:
        if entry in current or entry.rstrip("/") in current:
            _ui.info(f"{entry} is already included")
            continue
        blocked = exclude.matching_pattern(entry.rstrip("/"))
        if blocked:
            _ui.warning(f"{entry} is also matched by files.exclude {blocked!r}, so it stays out")
        current.append(entry)
        added.append(entry)
    if not added:
        return config
    raw = read_raw(root / CONFIG_NAME)
    raw.setdefault("files", {})
    if not isinstance(raw["files"], dict):
        raw["files"] = {}
    raw["files"]["include"] = current
    new = write_config(raw, root / CONFIG_NAME)
    _ui.success(f"Added {', '.join(added)} to files.include")
    return new


def withdraw_file(paths: PathLike | Iterable[PathLike], path: PathLike = ".") -> Config:
    """Remove entries from ``files.include``. An entry that is not listed is reported (with a
    hint when a wider pattern still includes it) and does not stop the others."""
    root = require_root(path)
    config = load_config(root)
    emit_warnings(config)
    current = list(config.files.include)
    include = PathMatcher(current, hide_dots=True)
    removed: list[str] = []
    for text in _as_list(paths):
        entry = _entry(text).rstrip("/")
        hits = [c for c in current if _entry(c).rstrip("/") == entry]
        if not hits:
            wider = include.matching_pattern(entry)
            hint = (
                f"; it is included by {wider!r} (add it to files.exclude to leave it out)"
                if wider
                else ""
            )
            _ui.warning(f"{text} is not in files.include{hint}")
            continue
        for hit in hits:
            current.remove(hit)
            removed.append(hit)
    if not removed:
        return config
    raw = read_raw(root / CONFIG_NAME)
    raw.setdefault("files", {})
    raw["files"]["include"] = current
    new = write_config(raw, root / CONFIG_NAME)
    _ui.success(f"Removed {', '.join(removed)} from files.include")
    return new
