"""Packages: the requirement set, validation at acquire time, and local/GitHub wheels.

``acquire_package(source="prebuilt")`` resolves the new requirement set at once, so an
unknown name, an unavailable package or a conflict fails before the config changes. Local
and GitHub packages are checked for shape here and built (``build_package_wheels``) at bind
time, in an isolated environment, into pure-Python wheels.
"""

from __future__ import annotations

import email.parser
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Literal

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from pyodidarian import _http, _ui, engine
from pyodidarian.collection import PathLike, require_root
from pyodidarian.config import (
    CONFIG_NAME,
    Config,
    emit_warnings,
    load_config,
    parse_github_spec,
    read_raw,
    write_config,
)
from pyodidarian.detect import parse_requirements_file
from pyodidarian.errors import BuildError, ConfigError, EngineError, HttpError, ResolutionError
from pyodidarian.resolver.environment import TargetEnvironment, target_environment
from pyodidarian.resolver.index import PYPI, IndexClient, index_label, metadata_from_wheel
from pyodidarian.resolver.pyodide_lock import PyodideLock
from pyodidarian.resolver.resolve import Closure, LocalWheel, parse_metadata, resolve

PackageSource = Literal["prebuilt", "local", "github"]
GITHUB_API = "https://api.github.com"
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SOURCE_DATE_EPOCH = "315532800"  # 1980-01-01, the earliest time a zip file can record


# --------------------------------------------------------------------------- resolution
@dataclass(frozen=True)
class Target:
    """Everything the resolver needs about the collection's Pyodide version."""

    version: engine.PyodideVersion
    lock: PyodideLock
    env: TargetEnvironment


def load_target(config: Config) -> Target:
    version = engine.select_version(config.pyodide.version)
    lock = engine.load_lock(version)
    return Target(version, lock, target_environment(version, lock))


def index_client(config: Config) -> IndexClient:
    """PyPI first, then ``packages.index-urls``."""
    return IndexClient((PYPI, *config.packages.index_urls))


def _requirement_key(req: Requirement) -> str:
    return str(canonicalize_name(req.name)) + str(req.marker or "")


def requirement_inputs(config: Config, *, warn: bool = True) -> list[str]:
    """``packages.requirements`` followed by the ``requirements-file`` entries, normalised,
    first spelling of each name (and marker) kept, so the list wins over the file.

    A file entry the list overrides with a different specifier or extras is reported with a
    warning; ``warn=False`` (``lockfile.inputs_hash``) keeps a bind to one warning.
    """
    seen: dict[str, str] = {}
    for text in config.packages.requirements:
        req = Requirement(text)
        seen.setdefault(_requirement_key(req), str(req))
    listed = set(seen)
    name = config.packages.requirements_file
    for text in parse_requirements_file(config.root / name) if name else ():
        req = Requirement(text)
        key = _requirement_key(req)
        kept = seen.setdefault(key, str(req))
        if warn and key in listed and Requirement(kept) != req:
            _ui.warning(f"`{req}` in {name} is overridden by packages.requirements `{kept}`")
    return list(seen.values())


def resolve_collection(
    config: Config,
    *,
    local_wheels: Sequence[LocalWheel] = (),
    target: Target | None = None,
    index: IndexClient | None = None,
    prefer: Mapping[str, str] | None = None,
) -> Closure:
    """Resolve the collection's requirements (plus built local/GitHub wheels). ``prefer``
    holds index package versions to keep while they still qualify (see ``resolve``)."""
    target = target or load_target(config)
    return resolve(
        requirement_inputs(config),
        env=target.env,
        lock=target.lock,
        index=index or index_client(config),
        extras_policy=config.packages.extras,
        local_wheels=local_wheels,
        cdn_url=target.version.cdn_url,
        prefer=prefer,
    )


# --------------------------------------------------------------------------- public API
@dataclass(frozen=True)
class CollectionPackages:
    """What ``collection_packages()`` returns."""

    requirements: tuple[str, ...]
    from_file: tuple[str, ...]  # entries read from packages.requirements-file
    local: tuple[str, ...]
    github: tuple[str, ...]
    index_urls: tuple[str, ...]
    extras: str

    def __repr__(self) -> str:
        parts = [f"requirements={list(self.requirements)}"]
        if self.from_file:
            parts.append(f"from_file={list(self.from_file)}")
        if self.local:
            parts.append(f"local={list(self.local)}")
        if self.github:
            parts.append(f"github={list(self.github)}")
        if self.index_urls:
            parts.append(f"index_urls={list(self.index_urls)}")
        return f"CollectionPackages({', '.join(parts)})"


def collection_packages(path: PathLike = ".") -> CollectionPackages:
    config = load_config(require_root(path))
    emit_warnings(config)
    from_file = (
        tuple(parse_requirements_file(config.root / config.packages.requirements_file))
        if config.packages.requirements_file
        else ()
    )
    return CollectionPackages(
        requirements=config.packages.requirements,
        from_file=from_file,
        local=config.packages.local,
        github=config.packages.github,
        index_urls=config.packages.index_urls,
        extras=config.packages.extras,
    )


def _as_list(packages: str | os.PathLike[str] | Iterable[str | os.PathLike[str]]) -> list[str]:
    items = [packages] if isinstance(packages, (str, os.PathLike)) else list(packages)
    return [os.fspath(p) for p in items]


def _local_entry(root: Path, text: str) -> str:
    target = (root / text).resolve()
    if not target.is_dir():
        raise ConfigError(f"{text} is not a directory", source=CONFIG_NAME)
    if not ((target / "pyproject.toml").is_file() or (target / "setup.py").is_file()):
        raise ConfigError(
            f"{text} has no pyproject.toml or setup.py, so it cannot be built into a wheel",
            source=CONFIG_NAME,
        )
    try:
        relpath = os.path.relpath(target, root.resolve())
    except ValueError as err:
        # Windows: os.path.relpath() raises when the two paths are on different drives.
        raise ConfigError(
            f"{text} is on a different drive than the collection root, so it cannot be "
            "stored as a relative path",
            source=CONFIG_NAME,
        ) from err
    rel = PurePosixPath(Path(relpath).as_posix())
    s = rel.as_posix()
    return s if s == "." or s.startswith("../") else f"./{s}"


def _github_key(spec: str) -> tuple[str, str, str]:
    owner, repo, subdir, _ = parse_github_spec(spec)
    return owner.lower(), repo.lower(), subdir


def _write_packages(root: Path, updates: Mapping[str, list[str]]) -> Config:
    raw = read_raw(root / CONFIG_NAME)
    section = raw.get("packages")
    if not isinstance(section, dict):
        section = {}
        raw["packages"] = section
    section.update(updates)
    return write_config(raw, root / CONFIG_NAME)


def acquire_package(
    packages: str | Iterable[str], path: PathLike = ".", source: PackageSource = "prebuilt"
) -> Config:
    """Add packages and return the new :class:`Config`.

    ``source="prebuilt"``: PEP 508 requirements from the Pyodide distribution or an index;
    the whole set is resolved first. ``"local"``: directories (relative to the collection
    root) holding a ``pyproject.toml`` or ``setup.py``. ``"github"``:
    ``owner/repo[/subdir][@ref]``. Nothing changes unless every entry is valid.
    """
    if source not in ("prebuilt", "local", "github"):
        raise ConfigError(f"source must be prebuilt, local or github, not {source!r}")
    items = _as_list(packages)
    if not items:
        raise ConfigError("acquire_package() needs at least one package")
    root = require_root(path)
    config = load_config(root)
    emit_warnings(config)
    problems: list[str] = []

    if source == "local":
        current = list(config.packages.local)
        known = {(root / c).resolve() for c in current}
        added = []
        for text in items:
            try:
                entry = _local_entry(root, text)
            except ConfigError as err:
                problems.append(err.problems[0])
                continue
            if (root / entry).resolve() in known:
                _ui.info(f"{entry} is already a local package")
                continue
            known.add((root / entry).resolve())
            current.append(entry)
            added.append(entry)
        if problems:
            raise ConfigError([*problems, "nothing was changed"])
        if not added:
            return config
        new = _write_packages(root, {"local": current})
        _ui.success(f"Added local package {', '.join(added)} (built at bind time)")
        return new

    if source == "github":
        current = list(config.packages.github)
        added = []
        for text in items:
            try:
                key = _github_key(text)
            except ValueError as err:
                problems.append(str(err))
                continue
            current = [c for c in current if _github_key(c) != key]
            current.append(text.strip())
            added.append(text.strip())
        if problems:
            raise ConfigError([*problems, "nothing was changed"])
        new = _write_packages(root, {"github": current})
        _ui.success(f"Added GitHub package {', '.join(added)} (downloaded and built at bind time)")
        return new

    requirements = list(config.packages.requirements)
    added = []
    for text in items:
        try:
            req = Requirement(text)
        except InvalidRequirement as err:
            problems.append(f"{text!r} is not a valid requirement: {err}")
            continue
        if req.url:
            problems.append(f"{text!r} is a direct URL; use source='local' or source='github'")
            continue
        name = canonicalize_name(req.name)
        requirements = [r for r in requirements if canonicalize_name(Requirement(r).name) != name]
        requirements.append(str(req))
        added.append(str(req))
    if problems:
        raise ConfigError([*problems, "nothing was changed"])
    candidate = replace(config, packages=replace(config.packages, requirements=tuple(requirements)))
    try:
        closure = _resolve_for_acquire(candidate)
    except (ResolutionError, EngineError, HttpError, ConfigError, BuildError) as err:
        raise ResolutionError(f"{err}; {CONFIG_NAME} was not changed") from err
    for message in closure.warnings:
        _ui.warning(message)
    new = _write_packages(root, {"requirements": requirements})
    for text in added:
        entry = closure.get(Requirement(text).name)
        if entry is None:
            where = "nowhere"
        elif entry.source == "distribution":
            where = "the Pyodide distribution"
        elif entry.origin:  # the collection's own local or GitHub package
            where = entry.origin
        else:
            where = index_label(entry.index_url or PYPI)
        version = entry.version if entry else "?"
        _ui.success(f"Added {text} ({version} from {where})")
    _ui.info(f"{len(closure)} packages in total")
    return new


def withdraw_package(packages: str | Iterable[str], path: PathLike = ".") -> Config:
    """Remove requirements (by name), local packages (by path) or GitHub packages (by
    ``owner/repo[/subdir]``, any ref). Unknown entries are reported and skipped."""
    items = _as_list(packages)
    root = require_root(path)
    config = load_config(root)
    emit_warnings(config)
    requirements = list(config.packages.requirements)
    local = list(config.packages.local)
    github = list(config.packages.github)
    removed: list[str] = []
    from_file = (
        {
            canonicalize_name(Requirement(r).name)
            for r in parse_requirements_file(root / config.packages.requirements_file)
        }
        if config.packages.requirements_file
        else set()
    )
    for text in items:
        hit = False
        try:
            name = canonicalize_name(Requirement(text).name)
        except InvalidRequirement:
            name = None
        if name:
            keep = [r for r in requirements if canonicalize_name(Requirement(r).name) != name]
            hit |= len(keep) != len(requirements)
            removed += [r for r in requirements if r not in keep]
            requirements = keep
        target = (root / text).resolve()
        keep = [c for c in local if (root / c).resolve() != target]
        hit |= len(keep) != len(local)
        removed += [c for c in local if c not in keep]
        local = keep
        try:
            key = _github_key(text)
        except ValueError:
            key = None
        if key:
            keep = [c for c in github if _github_key(c) != key]
            hit |= len(keep) != len(github)
            removed += [c for c in github if c not in keep]
            github = keep
        if name and name in from_file:
            also = "also " if hit else ""
            _ui.warning(
                f"{text} {also}comes from {config.packages.requirements_file}; edit that file "
                "to remove it"
            )
        elif not hit:
            _ui.warning(f"{text} is not one of the collection's packages")
    if not removed:
        return config
    new = _write_packages(root, {"requirements": requirements, "local": local, "github": github})
    _ui.success(f"Removed {', '.join(removed)}")
    return new


# --------------------------------------------------------------------------- building
def _installer() -> Literal["uv", "pip"]:
    if shutil.which("uv"):
        return "uv"
    if importlib.util.find_spec("pip") or importlib.util.find_spec("ensurepip"):
        return "pip"
    raise BuildError(
        "building local and GitHub packages needs uv (https://docs.astral.sh/uv/) on PATH or "
        "pip in the Python that runs pyodidarian; install one of them"
    )


def _runner(
    cmd: Sequence[str], cwd: str | None = None, extra_environ: Mapping[str, str] | None = None
) -> None:
    # A fixed timestamp makes backends that honour SOURCE_DATE_EPOCH produce identical wheels.
    env = {"SOURCE_DATE_EPOCH": SOURCE_DATE_EPOCH, **os.environ, **(extra_environ or {})}
    result = subprocess.run(
        list(cmd), cwd=cwd, env=env, capture_output=True, text=True, check=False
    )
    if result.stdout:
        _ui.detail(result.stdout.rstrip())
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, cmd, result.stdout, result.stderr)


def _runner_with(environ: Mapping[str, str]) -> Callable[..., None]:
    """:func:`_runner` with ``environ`` added to every build hook's environment."""

    def run(
        cmd: Sequence[str], cwd: str | None = None, extra_environ: Mapping[str, str] | None = None
    ) -> None:
        _runner(cmd, cwd, {**environ, **(extra_environ or {})})

    return run


def _tail(err: BaseException) -> str:
    inner = getattr(err, "exception", err)
    text = (getattr(inner, "stderr", None) or getattr(inner, "output", None) or "").strip()
    lines = text.splitlines()[-15:]
    return ("\n" + "\n".join(f"    {ln}" for ln in lines)) if lines else ""


# Written by the build backend, not the project: RECORD holds hashes and sizes, WHEEL names
# the backend version in its Generator line. Signatures of RECORD go with it.
_BACKEND_FILES = frozenset({"RECORD", "RECORD.jws", "RECORD.p7s", "WHEEL"})


def _dist_info_member(name: str) -> str | None:
    """``'METADATA'`` for ``'pkg-1.0.dist-info/METADATA'``; None outside ``*.dist-info/``."""
    top, sep, rest = name.partition("/")
    return rest if sep and top.endswith(".dist-info") else None


def _metadata_fingerprint(raw: bytes) -> bytes:
    """The METADATA fields the resolver reads, normalised: Name, Version, Requires-Python,
    Requires-Dist and Provides-Extra. Metadata-Version, field order, quoting and the
    licence fields a newer backend adds do not count."""
    msg = email.parser.BytesParser().parsebytes(raw, headersonly=True)

    def normal(text: str, parse: Callable[[str], object]) -> str:
        try:
            return str(parse(text))
        except (InvalidRequirement, InvalidSpecifier, InvalidVersion):
            return text.strip()

    fields = {
        "name": str(canonicalize_name(str(msg.get("Name") or ""))),
        "version": normal(str(msg.get("Version") or ""), Version),
        "requires-python": normal(str(msg.get("Requires-Python") or ""), SpecifierSet),
        "requires-dist": sorted(
            normal(str(r), Requirement) for r in msg.get_all("Requires-Dist") or []
        ),
        "provides-extra": sorted(
            str(canonicalize_name(str(e))) for e in msg.get_all("Provides-Extra") or []
        ),
    }
    return json.dumps(fields, sort_keys=True).encode()


def metadata_digest(raw: bytes) -> str:
    """sha256 of :func:`_metadata_fingerprint`: equal for two builds whose name, version and
    dependency metadata match, whatever else changed. ``lockfile.ensure_lock`` uses it to
    take a rebuilt local package's new hashes without resolving the collection again."""
    return hashlib.sha256(_metadata_fingerprint(raw)).hexdigest()


def _text_bytes(data: bytes) -> bytes:
    """``data`` with CRLF read as LF, unless it holds a NUL byte (git's test for binary)."""
    return data if b"\0" in data else data.replace(b"\r\n", b"\n")


def wheel_content_digest(data: bytes) -> str:
    """sha256 over what a wheel installs, stable across rebuilds of unchanged sources.

    Ignored: zip timestamps and permissions; ``RECORD`` and ``WHEEL`` in ``*.dist-info/``;
    the spelling of the ``.dist-info`` directory; everything in ``METADATA`` except the
    fields the resolver reads (see :func:`_metadata_fingerprint`); and, in every other
    member without a NUL byte, CRLF against LF line endings (see :func:`_text_bytes`). An
    isolated build installs the newest backend that matches ``build-system.requires``, so a
    new hatchling or setuptools release must not make ``bind --locked`` report a stale lock;
    and Git for Windows checks sources out with CRLF (``core.autocrlf=true``) where the CI
    runner checks out LF. A changed module, data file or dependency still changes the digest.
    """
    members: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in zf.namelist():
            if name.endswith("/"):
                continue
            inner = _dist_info_member(name)
            if inner is None:
                members[name] = hashlib.sha256(_text_bytes(zf.read(name))).digest()
            elif inner == "METADATA":
                members[".dist-info/METADATA"] = hashlib.sha256(
                    _metadata_fingerprint(zf.read(name))
                ).digest()
            elif inner not in _BACKEND_FILES:
                body = _text_bytes(zf.read(name))
                members[f".dist-info/{inner}"] = hashlib.sha256(body).digest()
    digest = hashlib.sha256()
    for name in sorted(members):
        digest.update(name.encode() + b"\0" + members[name])
    return digest.hexdigest()


def build_local_wheel(
    project_dir: Path,
    out_dir: Path,
    *,
    source: Literal["local", "github"] = "local",
    origin: str | None = None,
    commit: str | None = None,
    scm_version: str | None = None,
) -> LocalWheel:
    """Build ``project_dir`` into a pure wheel in ``out_dir`` (isolated build environment:
    uv when on PATH, else pip).

    ``scm_version`` is the version a project that takes its version from git builds as
    (``SETUPTOOLS_SCM_PRETEND_VERSION``, which setuptools-scm and hatch-vcs read); a project
    with a static version ignores it.
    """
    import build
    import build.env

    project_dir = Path(project_dir)
    label = origin or str(project_dir)
    if not ((project_dir / "pyproject.toml").is_file() or (project_dir / "setup.py").is_file()):
        raise BuildError(f"{label} has no pyproject.toml or setup.py")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _ui.info(f"Building {label}…")
    runner = _runner_with({"SETUPTOOLS_SCM_PRETEND_VERSION": scm_version} if scm_version else {})
    try:
        with build.env.DefaultIsolatedEnv(installer=_installer()) as env:
            builder = build.ProjectBuilder.from_isolated_env(env, project_dir, runner=runner)
            env.install(builder.build_system_requires)
            env.install(builder.get_requires_for_build("wheel"))
            wheel = Path(builder.build("wheel", out_dir))
    except (
        build.BuildException,
        build.BuildBackendException,
        subprocess.CalledProcessError,
        OSError,
        RuntimeError,
    ) as err:
        raise BuildError(f"could not build {label}: {err}{_tail(err)}") from None
    name, version, _, tags = parse_wheel_filename(wheel.name)
    if any(tag.abi != "none" or tag.platform != "any" for tag in tags):
        raise BuildError(
            f"{label} built {wheel.name}, a platform-specific wheel. Packages with compiled "
            "extensions need the Emscripten toolchain (pyodide build), which pyodidarian "
            "0.1.0 does not run; only pure-Python packages can be built"
        )
    data = wheel.read_bytes()
    metadata = metadata_from_wheel(data, wheel.name)
    requires, provides = parse_metadata(metadata)
    content = wheel_content_digest(data)
    return LocalWheel(
        name=str(canonicalize_name(name)),
        version=str(version),
        file_name=wheel.name,
        path=wheel,
        sha256=hashlib.sha256(data).hexdigest(),
        requires_dist=tuple(str(r) for r in requires),
        provides_extra=tuple(sorted(provides)),
        source=source,
        origin=label,
        commit=commit,
        content_sha256=content,
        metadata_sha256=metadata_digest(metadata),
    )


def _extract(archive: Path, dest: Path) -> Path:
    """Extract a codeload tarball safely; return its single top-level directory."""
    tops: set[str] = set()
    root = dest.resolve()
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            name = PurePosixPath(member.name)
            # Windows reads a backslash as a separator and `C:` as a drive, so refuse
            # those on every platform too (git for Windows refuses them on checkout).
            if (
                name.is_absolute()
                or ".." in name.parts
                or "\\" in member.name
                or any(PureWindowsPath(part).drive for part in name.parts)
            ):
                raise BuildError(f"refusing to extract {member.name!r} from the GitHub archive")
            if not (member.isfile() or member.isdir()):
                continue  # skip symlinks, devices
            tops.add(name.parts[0])
            target = dest.joinpath(*name.parts)
            if not target.resolve().is_relative_to(root):  # any other Windows path quirk
                raise BuildError(f"refusing to extract {member.name!r} from the GitHub archive")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            fh = tar.extractfile(member)
            assert fh is not None
            target.write_bytes(fh.read())
    if len(tops) != 1:
        raise BuildError("the GitHub archive does not have a single top-level directory")
    return dest / tops.pop()


def _github_failure(err: HttpError, what: str, token: str) -> BuildError:
    """A readable error for a failed GitHub API call, with the fix when one is known."""
    if err.status in (403, 429) and err.headers.get("x-ratelimit-remaining") == "0":
        fix = (
            "wait for the limit to reset or use a token with a higher limit"
            if token
            else "set GITHUB_TOKEN (in GitHub Actions: `GITHUB_TOKEN: ${{ github.token }}`); "
            "unauthenticated requests are limited to 60 an hour per IP address"
        )
        return BuildError(f"could not {what}: GitHub's API rate limit is used up; {fix}")
    return BuildError(f"could not {what}: {err}")


def fetch_github_source(
    spec: str, dest: Path, *, api_base: str | None = None, commit: str | None = None
) -> tuple[Path, str]:
    """Download ``owner/repo[/subdir][@ref]`` at its resolved commit into ``dest``.

    Returns ``(project directory, commit sha)``. The commit comes from the REST API
    (``/repos/{owner}/{repo}/commits/{ref}``), or is ``commit`` when given (the one the lock
    recorded; see :func:`pyodidarian.lockfile.locked_commits`), and the source from its
    tarball endpoint (``/repos/{owner}/{repo}/tarball/{sha}``), which redirects to a
    pre-signed codeload URL. ``GITHUB_TOKEN`` is sent to the API only:
    :mod:`pyodidarian._http` never forwards ``Authorization`` to a redirect target.
    ``api_base`` defaults to GitHub's (tests override it).
    """
    api = (api_base or GITHUB_API).rstrip("/")
    owner, repo, subdir, ref = parse_github_spec(spec)
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else None
    if commit is not None:
        sha = commit.strip().lower()
    else:
        try:
            resp = _http.get(
                f"{api}/repos/{owner}/{repo}/commits/{ref or 'HEAD'}",
                accept="application/vnd.github.sha",
                headers=headers,
            )
        except HttpError as err:
            if err.status in (404, 422):
                hint = "" if token else " (a private repository needs GITHUB_TOKEN)"
                raise BuildError(
                    f"GitHub has no {owner}/{repo} at {ref or 'its default branch'}{hint}"
                ) from None
            raise _github_failure(err, f"look up {spec} on GitHub", token) from None
        sha = resp.body.decode().strip()
    if not _SHA_RE.match(sha):
        raise BuildError(f"GitHub returned an unexpected commit id for {spec}: {sha[:60]!r}")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / "source.tar.gz"
    try:
        _http.download(f"{api}/repos/{owner}/{repo}/tarball/{sha}", archive, headers=headers)
    except HttpError as err:
        if commit is not None and err.status in (404, 422):
            raise BuildError(
                f"{spec}: the locked commit {sha[:7]} is no longer on GitHub; run "
                "`pyodidarian bind --upgrade` to lock the current one"
            ) from None
        raise _github_failure(err, f"download {spec}", token) from None
    top = _extract(archive, dest / "src")
    archive.unlink()
    project = top / subdir if subdir else top
    if not project.is_dir():
        raise BuildError(f"{spec}: {owner}/{repo}@{sha[:7]} has no directory {subdir}")
    return project, sha


def build_package_wheels(
    config: Config,
    out_dir: Path,
    *,
    commits: Mapping[str, str] | None = None,
    versions: Mapping[str, str] | None = None,
) -> list[LocalWheel]:
    """Build every ``packages.local`` and ``packages.github`` entry into ``out_dir``.

    ``commits`` maps a ``packages.github`` entry, exactly as written in the config, to the
    commit to build (``lockfile.locked_commits(config)``); an entry it does not name is
    built at its ref's current commit. ``versions`` maps a ``packages.local`` entry to the
    version the lock recorded (``lockfile.locked_versions(config)``): a project that takes
    its version from git (setuptools-scm, hatch-vcs) builds as that version, so the next
    commit, including the one that commits the lock, does not make the lock stale, while a
    project with a static version ignores it and a real version bump still does.
    """
    commits = commits or {}
    versions = versions or {}
    wheels: list[LocalWheel] = []
    for entry in config.packages.local:
        wheels.append(
            build_local_wheel(
                (config.root / entry).resolve(),
                out_dir,
                source="local",
                origin=entry,
                scm_version=versions.get(entry),
            )
        )
    for spec in config.packages.github:
        with tempfile.TemporaryDirectory(prefix="pyodidarian-github-") as tmp:
            project, sha = fetch_github_source(spec, Path(tmp), commit=commits.get(spec))
            wheels.append(
                build_local_wheel(project, out_dir, source="github", origin=spec, commit=sha)
            )
    names: dict[str, str] = {}
    for w in wheels:
        if w.name in names:
            raise BuildError(f"{names[w.name]} and {w.origin} both build {w.name}")
        names[w.name] = w.origin
    return wheels


def _resolve_for_acquire(config: Config) -> Closure:
    """:func:`resolve_collection` for :func:`acquire_package`, with the collection's local
    and GitHub packages built first (into a temporary directory that is always removed), so
    a requirement naming one of them (``mylib[plot]``) resolves against its wheel, not an
    index that lacks the project or holds another one of the same name."""
    if not (config.packages.local or config.packages.github):
        return resolve_collection(config)
    with tempfile.TemporaryDirectory(prefix="pyodidarian-acquire-") as tmp:
        return resolve_collection(config, local_wheels=build_package_wheels(config, Path(tmp)))
