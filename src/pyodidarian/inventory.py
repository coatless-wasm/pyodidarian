"""Diagnostics: can Pyodide install these packages, and is this collection healthy?

Both functions report problems instead of raising for them: an unreachable index makes rows
``unknown`` with one warning, and ``diagnose_collection`` collects every problem it finds
before it prints a summary.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from packaging.requirements import InvalidRequirement, Requirement

from pyodidarian import _http, _output, _ui, engine, lockfile
from pyodidarian import packages as pkgs
from pyodidarian.bind import input_problems, resolve_roles
from pyodidarian.collection import PathLike, collection_root
from pyodidarian.config import LOCK_NAME, Config, load_config, parse_github_spec
from pyodidarian.errors import (
    BuildError,
    ConfigError,
    EngineError,
    FilesError,
    HttpError,
    LockError,
    ResolutionError,
)
from pyodidarian.files import select_files
from pyodidarian.resolver.environment import target_environment
from pyodidarian.resolver.index import ACCEPT, IndexClient, index_label
from pyodidarian.resolver.resolve import resolve
from pyodidarian.viewer import VENDOR

Status = Literal["distribution", "pypi", "local", "github", "unavailable", "unknown"]
Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class InventoryRow:
    """One requirement: where Pyodide would get it (``status``), which version, and why."""

    requirement: str
    status: Status
    version: str | None
    detail: str

    def __repr__(self) -> str:
        version = f" {self.version}" if self.version else ""
        return f"InventoryRow({self.requirement!r}: {self.status}{version})"


def _target(config: Config | None) -> pkgs.Target:
    if config is not None:
        return pkgs.load_target(config)
    version = engine.default_version()
    lock = engine.load_lock(version)
    return pkgs.Target(version, lock, target_environment(version, lock))


def inventory_rows(requirements: Iterable[str], config: Config | None) -> list[InventoryRow]:
    """Resolve each requirement on its own, without printing anything."""
    items = list(requirements)
    try:
        target = _target(config)
    except (EngineError, ResolutionError) as err:
        _ui.warning(f"{err}; the packages could not be checked")
        return [InventoryRow(text, "unknown", None, str(err)) for text in items]
    index = pkgs.index_client(config) if config else IndexClient((pkgs.PYPI,))
    policy = config.packages.extras if config else "ignore"
    rows: list[InventoryRow] = []
    unreachable: list[HttpError] = []
    for text in items:
        try:
            name = Requirement(text).name
            closure = resolve(
                [text],
                env=target.env,
                lock=target.lock,
                index=index,
                extras_policy=policy,
                cdn_url=target.version.cdn_url,
            )
        except InvalidRequirement as err:
            rows.append(InventoryRow(text, "unavailable", None, f"not a valid requirement: {err}"))
            continue
        except ResolutionError as err:
            rows.append(InventoryRow(text, "unavailable", None, str(err)))
            continue
        except HttpError as err:
            unreachable.append(err)
            rows.append(InventoryRow(text, "unknown", None, str(err)))
            continue
        entry = closure.get(name)
        if entry is None:
            rows.append(InventoryRow(text, "unknown", None, "not in the resolved set"))
            continue
        where = (
            "the Pyodide distribution"
            if entry.source == "distribution"
            else index_label(entry.index_url or pkgs.PYPI)
        )
        extra = len(closure) - 1
        detail = f"{entry.version} from {where}" + (
            f", with {extra} dependenc{'y' if extra == 1 else 'ies'}" if extra else ""
        )
        rows.append(InventoryRow(text, entry.source, entry.version, detail))
    if unreachable:
        _ui.warning(
            f"The package index could not be reached, so {len(unreachable)} package(s) are "
            f"unknown ({unreachable[0]})"
        )
    return rows


def _source_rows(config: Config) -> list[InventoryRow]:
    rows = []
    for spec in config.packages.local:
        where = config.root / spec
        if (where / "pyproject.toml").is_file() or (where / "setup.py").is_file():
            rows.append(InventoryRow(spec, "local", None, f"built from {spec} at bind time"))
        else:
            rows.append(
                InventoryRow(spec, "unavailable", None, f"{spec} has no pyproject.toml or setup.py")
            )
    for spec in config.packages.github:
        try:
            parse_github_spec(spec)
        except ValueError as err:
            rows.append(InventoryRow(spec, "unavailable", None, str(err)))
        else:
            rows.append(
                InventoryRow(spec, "github", None, "downloaded from GitHub and built at bind time")
            )
    return rows


def check_inventory(
    packages: str | Sequence[str] | None = None, path: PathLike = "."
) -> list[InventoryRow]:
    """Where Pyodide would get each package, printed and returned as rows.

    With ``packages=None`` the collection's own requirements (the list and the requirements
    file), local packages and GitHub packages are checked. Named ``packages`` are checked
    against the collection's Pyodide version and indexes, or the defaults outside one.
    """
    root = collection_root(path)
    config = load_config(root) if root is not None else None
    if packages is None:
        if config is None:
            raise ConfigError(
                "check_inventory() needs package names outside a collection, e.g. "
                "check_inventory(['numpy'])"
            )
        rows = inventory_rows(pkgs.requirement_inputs(config), config) + _source_rows(config)
    else:
        items = [packages] if isinstance(packages, str) else list(packages)
        rows = inventory_rows(items, config)
    for row in rows:
        if row.status == "unavailable":
            _ui.failure(f"{row.requirement}: {row.detail.splitlines()[0]}")
        elif row.status == "unknown":
            _ui.info(f"{row.requirement}: unknown")
        else:
            _ui.success(f"{row.requirement}: {row.detail}")
    return rows


# --------------------------------------------------------------------------- diagnose
@dataclass(frozen=True)
class Problem:
    severity: Severity
    area: str
    message: str

    def __repr__(self) -> str:
        return f"Problem({self.severity}, {self.area}: {self.message})"


@dataclass(frozen=True)
class Diagnosis:
    """Every problem ``diagnose_collection`` found; ``ok`` is True when none is an error."""

    problems: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(p.severity == "error" for p in self.problems)

    def __repr__(self) -> str:
        errors = sum(p.severity == "error" for p in self.problems)
        warnings = len(self.problems) - errors
        return f"Diagnosis(ok={self.ok}, {errors} errors, {warnings} warnings)"


def vendor_problems() -> list[Problem]:
    """Vendored exlibris files whose sha256 differs from ``PROVENANCE.json``."""
    provenance = json.loads((VENDOR / "PROVENANCE.json").read_text(encoding="utf-8"))
    out = []
    for name, digest in provenance.get("files", {}).items():
        try:
            data = (VENDOR / name).read_bytes()
        except OSError:
            out.append(Problem("error", "viewer", f"the vendored exlibris file {name} is missing"))
            continue
        if hashlib.sha256(data).hexdigest() != digest:
            out.append(
                Problem(
                    "error",
                    "viewer",
                    f"the vendored exlibris file {name} differs from PROVENANCE.json; "
                    "reinstall pyodidarian",
                )
            )
    return out


def _reachable(label: str, url: str, accept: str | None = None) -> Problem | None:
    try:
        _http.get(url, accept=accept)
    except HttpError as err:
        return Problem(
            "warning",
            "network",
            f"{label} could not be reached ({err}); builds that need a download will fail",
        )
    return None


def _lock_problems(config: Config, version: engine.PyodideVersion) -> list[Problem]:
    path = config.root / LOCK_NAME
    if not path.is_file():
        return [
            Problem("warning", "lock", f"there is no {LOCK_NAME} yet; `pyodidarian bind` writes it")
        ]
    try:
        lock = lockfile.read_lock(path)
        inputs = lockfile.inputs_hash(config, version)
    except (LockError, ConfigError) as err:
        return [Problem("error", "lock", str(err))]
    wheels = []
    if config.packages.local or config.packages.github:
        try:
            # Built as bind builds them (Task 10): GitHub packages at the locked commit,
            # git-versioned local packages at the locked version.
            with tempfile.TemporaryDirectory(prefix="pyodidarian-diagnose-") as tmp:
                wheels = pkgs.build_package_wheels(
                    config,
                    Path(tmp),
                    commits=lockfile.locked_commits(config),
                    versions=lockfile.locked_versions(config),
                )
        except (BuildError, HttpError) as err:
            return [
                Problem(
                    "warning",
                    "lock",
                    f"cannot check the lock without building the local and GitHub packages: {err}",
                )
            ]
    reason = lockfile.lock_status(lock, inputs=inputs, local_wheels=wheels)
    if reason:
        return [
            Problem(
                "warning",
                "lock",
                f"{LOCK_NAME} is out of date: {reason}; run `pyodidarian bind` and commit it",
            )
        ]
    return []


def diagnose_collection(path: PathLike = ".") -> Diagnosis:
    """Check a collection and print every problem found; never raises for one."""
    problems: list[Problem] = []
    root = collection_root(path)
    config: Config | None = None
    if root is None:
        problems.append(
            Problem(
                "error",
                "config",
                f"{Path(path).resolve()} is not inside a collection; run `pyodidarian catalog`",
            )
        )
    else:
        try:
            config = load_config(root)
        except ConfigError as err:
            problems += [Problem("error", "config", p) for p in err.problems]
    version = engine.default_version()
    if config is not None:
        problems += [Problem("warning", "config", w) for w in config.warnings]
        try:
            selection = select_files(config)
        except FilesError as err:
            problems.append(Problem("error", "files", str(err)))
        else:
            problems += [
                Problem("warning", "files", f"files.include pattern {p!r} matches no file")
                for p in selection.unmatched
            ]
            try:
                resolve_roles(config, selection)
            except ConfigError as err:
                problems += [Problem("error", "files", p) for p in err.problems]
        # The files bind would stop on, lock or no lock (M31: never "no problems" for a
        # collection bind rejects).
        problems += [Problem("error", "files", p) for p in input_problems(config)]
        try:
            _output.check_output_dir(config)
        except FilesError as err:
            problems.append(Problem("error", "output", str(err)))
        try:
            version = engine.select_version(config.pyodide.version, warn=False)
        except EngineError as err:
            problems.append(Problem("error", "engine", str(err)))
        else:
            if not version.tested:
                problems.append(
                    Problem(
                        "warning",
                        "engine",
                        f"Pyodide {version.version} is not in the tested list; the site may not "
                        "boot",
                    )
                )
            problems += _lock_problems(config, version)
    problems += vendor_problems()
    for check in (
        _reachable("The Pyodide CDN", version.cdn_url + engine.LOCK_FILE),
        _reachable("PyPI", pkgs.PYPI + "micropip/", ACCEPT),
    ):
        if check:
            problems.append(check)
    for p in problems:
        (_ui.failure if p.severity == "error" else _ui.warning)(f"{p.area}: {p.message}")
    diagnosis = Diagnosis(problems)
    errors = sum(p.severity == "error" for p in problems)
    if not problems:
        _ui.success("No problems found")
    elif diagnosis.ok:
        _ui.success(f"No errors ({len(problems)} warning(s))")
    else:
        _ui.failure(f"{errors} error(s), {len(problems) - errors} warning(s)")
    return diagnosis
