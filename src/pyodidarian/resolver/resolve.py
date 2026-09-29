"""Greedy, micropip-style resolver: requirements -> a :class:`Closure` of wheels.

Rules (micropip 0.11.1 semantics; see the pyodidarian design spec):

1. Local and GitHub wheels built for this collection win for their own names.
2. Distribution first: a name in the Pyodide lock whose version satisfies the (merged)
   specifier comes from the lock, and its dependencies are the lock's ``depends`` edges,
   never the wheel's ``Requires-Dist``.
3. Otherwise the first index that has the project: the newest non-yanked release matching
   the specifier with a compatible wheel; ``Requires-Dist`` from PEP 658 metadata. A yanked
   release is a last resort, with a warning. ``prefer`` (a lock refresh passes the locked
   versions) picks its version instead while that still matches with a compatible,
   non-yanked wheel.
4. Markers are evaluated in the Pyodide environment. Extras apply to index packages; on
   distribution packages they are dropped with a warning unless the policy is ``install``.
   An extra the package does not provide is an error (micropip raises ``KeyError``).
   Extras that arrive after their package was selected (``textual`` needs
   ``markdown-it-py[linkify]`` when ``markdown-it-py`` was already chosen without extras)
   are dropped with a warning, because micropip answers "Requirement already satisfied"
   and never reads them; the ``install`` policy adds them instead. Known approximation:
   micropip evaluates ``extra ==`` markers against every extra seen in the transaction,
   while this resolver uses the requesting package's own extras. The two differ only for a
   dependency whose marker names an extra its parent was not asked for, which micropip's
   own per-extra filtering of ``Requires-Dist`` already removes in practice.
5. ``requires-python`` mismatches warn; micropip ignores them.
6. Greedy, breadth-first, no backtracking. Same-name specifiers already queued are merged
   before a version is picked. A later requirement the selection does not satisfy is a
   :class:`ResolutionError` naming both requirement chains.
"""

from __future__ import annotations

import difflib
import email.parser
from collections import deque
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import (
    InvalidSdistFilename,
    InvalidWheelFilename,
    canonicalize_name,
    parse_sdist_filename,
    parse_wheel_filename,
)
from packaging.version import InvalidVersion, Version

from pyodidarian.engine import CDN_TEMPLATE
from pyodidarian.errors import ResolutionError
from pyodidarian.resolver.environment import TargetEnvironment
from pyodidarian.resolver.index import IndexClient, IndexFile, IndexPage, index_label
from pyodidarian.resolver.pyodide_lock import LockEntry, PyodideLock

Source = Literal["distribution", "pypi", "local", "github"]
ExtrasPolicy = Literal["ignore", "install"]


@dataclass(frozen=True)
class LocalWheel:
    """A pure wheel built from ``packages.local`` or ``packages.github`` (packages.py)."""

    name: str  # canonical
    version: str
    file_name: str
    path: Path
    sha256: str
    requires_dist: tuple[str, ...]
    provides_extra: tuple[str, ...]
    source: Literal["local", "github"]
    origin: str  # the config entry, e.g. "./mypkg" or "user/repo@v1"
    commit: str | None = None  # GitHub: the resolved commit sha
    content_sha256: str = ""  # digest of the wheel's members, stable across rebuilds
    metadata_sha256: str = ""  # digest of the METADATA fields the resolver reads


@dataclass(frozen=True)
class ClosureEntry:
    name: str  # canonical
    version: str
    source: Source
    file_name: str  # the identity of the entry
    url: str | None  # distribution / index wheels
    path: str | None  # local / GitHub wheels (the built file)
    sha256: str | None
    depends: tuple[str, ...]  # canonical names of the entries this one pulls in
    origin: str | None = None  # local / GitHub: the config entry
    commit: str | None = None  # GitHub: the resolved commit
    index_url: str | None = None  # index wheels: the index that served it
    content_sha256: str | None = None  # local / GitHub: see LocalWheel.content_sha256
    metadata_sha256: str | None = None  # local / GitHub: see LocalWheel.metadata_sha256

    @property
    def pin(self) -> str:
        return f"{self.name}=={self.version}"


@dataclass(frozen=True)
class Closure:
    entries: tuple[ClosureEntry, ...]  # sorted by name
    warnings: tuple[str, ...]
    pyodide_version: str
    abi: str

    def __iter__(self) -> Iterator[ClosureEntry]:
        return iter(self.entries)

    def __len__(self) -> int:
        return len(self.entries)

    def get(self, name: str) -> ClosureEntry | None:
        key = canonicalize_name(name)
        return next((e for e in self.entries if e.name == key), None)

    def names(self) -> tuple[str, ...]:
        return tuple(e.name for e in self.entries)

    def by_source(self, source: Source) -> tuple[ClosureEntry, ...]:
        return tuple(e for e in self.entries if e.source == source)

    def __repr__(self) -> str:
        counts = ", ".join(
            f"{sum(e.source == s for e in self.entries)} {s}"
            for s in ("distribution", "pypi", "local", "github")
            if any(e.source == s for e in self.entries)
        )
        summary = counts or "none"
        return f"Closure({len(self.entries)} packages: {summary}; Pyodide {self.pyodide_version})"


@dataclass
class _Pending:
    req: Requirement
    chain: tuple[str, ...]  # pins from the root requirement down to the parent
    parent: str | None
    parent_extras: frozenset[str]

    @property
    def via(self) -> str:
        return "requested" if not self.chain else "required by " + " <- ".join(reversed(self.chain))

    @property
    def text(self) -> str:
        return f"{self.req} ({self.via})"


@dataclass
class _Node:
    name: str
    version: str
    source: Source
    file_name: str
    url: str | None
    path: str | None
    sha256: str | None
    first: str  # "<requirement> (<via>)" of the requirement that selected it
    chain: tuple[str, ...]
    depends: list[str] = field(default_factory=list)
    extras: set[str] = field(default_factory=set)
    requires: tuple[Requirement, ...] = ()
    provides: frozenset[str] = frozenset()
    origin: str | None = None
    commit: str | None = None
    index_url: str | None = None
    content_sha256: str | None = None
    metadata_sha256: str | None = None

    @property
    def pin(self) -> str:
        return f"{self.name}=={self.version}"


def _versions(prefer: Mapping[str, str]) -> dict[str, Version]:
    """``prefer`` keyed by canonical name, with its versions parsed; invalid ones dropped."""
    parsed: dict[str, Version] = {}
    for name, text in prefer.items():
        try:
            parsed[canonicalize_name(name)] = Version(text)
        except InvalidVersion:
            continue
    return parsed


def _parse_requires(texts: Sequence[str], owner: str) -> tuple[Requirement, ...]:
    """Parse ``Requires-Dist`` entries; one that is not valid fails, as in micropip."""
    reqs = []
    for text in texts:
        try:
            reqs.append(Requirement(text))
        except InvalidRequirement as err:
            raise ResolutionError(
                f"{owner} declares Requires-Dist {text!r}, which is not a valid requirement "
                f"(micropip rejects it too): {err}"
            ) from None
    return tuple(reqs)


def parse_metadata(raw: bytes) -> tuple[tuple[Requirement, ...], frozenset[str]]:
    """``(Requires-Dist, Provides-Extra)`` from a METADATA file; extras canonicalized.

    Raises :class:`ResolutionError` for a ``Requires-Dist`` entry that is not a valid
    requirement, as micropip does.
    """
    msg = email.parser.BytesParser().parsebytes(raw, headersonly=True)
    owner = " ".join(str(v) for v in (msg.get("Name"), msg.get("Version")) if v) or "a package"
    reqs = _parse_requires(msg.get_all("Requires-Dist") or [], owner)
    extras = frozenset(canonicalize_name(e) for e in msg.get_all("Provides-Extra") or [])
    return reqs, extras


def _source_label(node: _Node) -> str:
    if node.source == "distribution":
        return "the Pyodide distribution"
    if node.source in ("local", "github"):
        return f"the {node.source} package {node.origin}"
    return index_label(node.index_url or "")


class _Resolver:
    def __init__(
        self,
        *,
        env: TargetEnvironment,
        lock: PyodideLock,
        index: IndexClient,
        extras_policy: ExtrasPolicy,
        local_wheels: Sequence[LocalWheel],
        cdn_url: str,
        workers: int,
        prefer: Mapping[str, str],
    ) -> None:
        self.env, self.lock, self.index = env, lock, index
        self.extras_policy = extras_policy
        self.local = {w.name: w for w in local_wheels}
        self.prefer = _versions(prefer)
        self.cdn_url = cdn_url
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.futures: dict[str, Future[IndexPage | None]] = {}
        self.nodes: dict[str, _Node] = {}
        self.queue: deque[_Pending] = deque()
        self.warnings: list[str] = []

    # ---- queue ---------------------------------------------------------------------
    def _prefetch(self, name: str) -> Future[IndexPage | None]:
        if name not in self.futures:
            self.futures[name] = self.pool.submit(self.index.project, name)
        return self.futures[name]

    def _push(
        self, req: Requirement, chain: tuple[str, ...], parent: str | None, extras: frozenset[str]
    ) -> None:
        name = canonicalize_name(req.name)
        entry = self.lock.get(name)
        speculative = (
            name not in self.nodes
            and name not in self.local
            and not (entry and req.specifier.contains(entry.version, prereleases=True))
            and self.env.marker_ok(req.marker, extras)
        )
        if speculative:
            self._prefetch(name)  # correctness does not depend on this
        self.queue.append(_Pending(req, chain, parent, extras))

    def _push_requires(self, node: _Node, reqs: Sequence[Requirement], extras: set[str]) -> None:
        chain = (*node.chain, node.pin)
        for r in reqs:
            self._push(r, chain, node.name, frozenset(extras))

    # ---- main loop -----------------------------------------------------------------
    def run(self, requirements: Sequence[str]) -> list[_Node]:
        try:
            for text in requirements:
                try:
                    req = Requirement(text)
                except InvalidRequirement as err:
                    raise ResolutionError(f"{text!r} is not a valid requirement: {err}") from None
                self._push(req, (), None, frozenset())
            for wheel in self.local.values():
                self._push(Requirement(f"{wheel.name}=={wheel.version}"), (), None, frozenset())
            while self.queue:
                self._step(self.queue.popleft())
            return list(self.nodes.values())
        finally:
            self.pool.shutdown(wait=False, cancel_futures=True)

    def _step(self, p: _Pending) -> None:
        req = p.req
        if not self.env.marker_ok(req.marker, p.parent_extras):
            return
        name = canonicalize_name(req.name)
        extras: set[str] = {str(canonicalize_name(e)) for e in req.extras}
        if p.parent and name != p.parent and name not in self.nodes[p.parent].depends:
            self.nodes[p.parent].depends.append(name)
        if req.url:
            raise ResolutionError(
                f"{p.text}: direct URL requirements are not supported; use packages.local or "
                "packages.github"
            )
        if name in self.nodes:
            self._recheck(self.nodes[name], p, extras)
            return
        spec = SpecifierSet(str(req.specifier))
        merged = [p.text]
        requested = [p]
        for q in self.queue:
            if canonicalize_name(q.req.name) == name and self.env.marker_ok(
                q.req.marker, q.parent_extras
            ):
                spec &= q.req.specifier
                extras |= {str(canonicalize_name(e)) for e in q.req.extras}
                merged.append(q.text)
                requested.append(q)
        if name in self.local:
            self._select_local(self.local[name], p, spec, extras, merged, requested)
            return
        entry = self.lock.get(name)
        if entry and spec.contains(entry.version, prereleases=True):
            self._select_distribution(entry, p, extras, requested)
            return
        self._select_index(name, p, spec, extras, entry, merged, requested)

    def _recheck(self, node: _Node, p: _Pending, extras: set[str]) -> None:
        if not p.req.specifier.contains(node.version, prereleases=True):
            raise ResolutionError(
                f"conflict: {p.text} is not satisfied by {node.pin} from "
                f"{_source_label(node)}, which was selected for {node.first}"
            )
        new = extras - node.extras
        if not new:
            return
        if node.source == "distribution" or self.extras_policy == "install":
            node.extras |= new
            self._add_extras(node, new, [p])
            return
        # micropip: the package is already in the transaction, so the requirement is
        # "already satisfied" and its extras are never read.
        listed = ", ".join(sorted(new))
        self.warnings.append(
            f"extras [{listed}] on {node.pin}, requested by {p.text}, were ignored: "
            f"{node.name} was already selected for {node.first}, and micropip does not add "
            f"extras to a package it has already chosen (list {node.name}[{listed}] in "
            "packages.requirements, or set packages.extras: install, to add them)"
        )

    # ---- selection -----------------------------------------------------------------
    def _select_local(
        self,
        wheel: LocalWheel,
        p: _Pending,
        spec: SpecifierSet,
        extras: set[str],
        merged: list[str],
        requested: Sequence[_Pending],
    ) -> None:
        if not spec.contains(wheel.version, prereleases=True):
            raise ResolutionError(
                f"cannot satisfy {'; '.join(merged)}: the {wheel.source} package "
                f"{wheel.origin} builds {wheel.name} {wheel.version}"
            )
        reqs = _parse_requires(wheel.requires_dist, f"the {wheel.source} package {wheel.origin}")
        node = _Node(
            name=wheel.name,
            version=wheel.version,
            source=wheel.source,
            file_name=wheel.file_name,
            url=None,
            path=str(wheel.path),
            sha256=wheel.sha256,
            first=p.text,
            chain=p.chain,
            requires=reqs,
            provides=frozenset(canonicalize_name(e) for e in wheel.provides_extra),
            origin=wheel.origin,
            commit=wheel.commit,
            content_sha256=wheel.content_sha256 or None,
            metadata_sha256=wheel.metadata_sha256 or None,
        )
        self.nodes[node.name] = node
        self._check_extras(node, extras, requested)
        node.extras |= extras
        self._push_requires(node, node.requires, extras)

    def _select_distribution(
        self, entry: LockEntry, p: _Pending, extras: set[str], requested: Sequence[_Pending]
    ) -> None:
        node = _Node(
            name=entry.name,
            version=entry.version,
            source="distribution",
            file_name=entry.file_name,
            url=self.cdn_url + entry.file_name,
            path=None,
            sha256=entry.sha256,
            first=p.text,
            chain=p.chain,
        )
        self.nodes[node.name] = node
        self._push_requires(node, [Requirement(d) for d in entry.depends], set())
        if extras:
            node.extras |= extras
            self._add_extras(node, extras, requested)

    def _select_index(
        self,
        name: str,
        p: _Pending,
        spec: SpecifierSet,
        extras: set[str],
        entry: LockEntry | None,
        merged: list[str],
        requested: Sequence[_Pending],
    ) -> None:
        page = self._prefetch(name).result()
        head = f"cannot satisfy {p.text}"
        if len(merged) > 1:
            head += f" (combined with {'; '.join(merged[1:])} into {name}{spec})"
        lock_note = (
            f"the Pyodide distribution has {name} {entry.version}, which does not satisfy {spec}"
            if entry
            else None
        )
        if page is None:
            labels = ", ".join(index_label(u) for u in self.index.index_urls)
            parts = [
                lock_note or "not in the Pyodide distribution",
                f"no index has a project named {name} (checked {labels})",
            ]
            raise ResolutionError(f"{head}: {'; '.join(parts)}{self._hint(p.req.name)}")
        version, chosen, notes = self._pick(page, spec, name)
        if chosen is None:
            parts = [n for n in (lock_note, notes) if n]
            raise ResolutionError(f"{head}: {'; '.join(parts)}{self._hint(p.req.name)}")
        if entry:
            self.warnings.append(
                f"{name}: using {index_label(page.index_url)} {version} instead of the Pyodide "
                f"distribution's {entry.version} ({spec} excludes it)"
            )
        if chosen.yanked:
            reason = f" ({chosen.yanked_reason})" if chosen.yanked_reason else ""
            self.warnings.append(
                f"{name}=={version} is yanked{reason}; used because no other release matches {spec}"
            )
        if chosen.requires_python:
            try:
                ok = SpecifierSet(chosen.requires_python).contains(
                    self.env.python, prereleases=True
                )
            except InvalidSpecifier:
                ok = True
            if not ok:
                self.warnings.append(
                    f"{name}=={version} declares requires-python {chosen.requires_python!r}, but "
                    f"Pyodide {self.env.pyodide_version} runs Python {self.env.python_full}; "
                    "micropip installs it anyway"
                )
        try:
            reqs, provides = parse_metadata(self.index.metadata(chosen))
        except ResolutionError as err:
            raise ResolutionError(f"{p.text}: {err}") from None
        node = _Node(
            name=name,
            version=str(version),
            source="pypi",
            file_name=chosen.filename,
            url=chosen.url,
            path=None,
            sha256=chosen.sha256,
            first=p.text,
            chain=p.chain,
            requires=reqs,
            provides=provides,
            index_url=page.index_url,
        )
        self.nodes[name] = node
        self._check_extras(node, extras, requested)
        node.extras |= extras
        self._push_requires(node, reqs, extras)

    def _pick(
        self, page: IndexPage, spec: SpecifierSet, name: str
    ) -> tuple[Version | None, IndexFile | None, str | None]:
        """The preferred release, else the newest matching release with a compatible
        wheel; else (None, None, why)."""
        compatible: dict[Version, list[tuple[int, int, IndexFile]]] = {}
        versions: set[Version] = set()
        for order, f in enumerate(page.files):
            try:
                if f.filename.endswith(".whl"):
                    _, ver, _, _ = parse_wheel_filename(f.filename)
                else:
                    _, ver = parse_sdist_filename(f.filename)
            except (InvalidWheelFilename, InvalidSdistFilename, InvalidVersion):
                continue
            versions.add(ver)
            prio = self.env.wheel_priority(f.filename) if f.filename.endswith(".whl") else None
            if prio is not None:
                compatible.setdefault(ver, []).append((prio, order, f))
        for text in page.versions:
            try:
                versions.add(Version(text))
            except InvalidVersion:
                continue
        in_spec = sorted(spec.filter(versions), reverse=True)
        preferred = self.prefer.get(name)
        if preferred is not None and preferred in in_spec and preferred in compatible:
            best = min(compatible[preferred], key=lambda item: (item[0], item[1]))[2]
            if not best.yanked:
                return preferred, best, None
        yanked: list[tuple[Version, IndexFile]] = []
        for ver in in_spec:
            files = compatible.get(ver)
            if not files:
                continue
            best = min(files, key=lambda item: (item[0], item[1]))[2]
            if best.yanked:
                yanked.append((ver, best))
                continue
            return ver, best, None
        if yanked:
            return yanked[0][0], yanked[0][1], None
        label = index_label(page.index_url)
        if not versions:
            why = f"{label} lists no releases of {name}"
        elif not in_spec:
            why = f"{label} has no release matching {spec or '*'} (newest {max(versions)})"
        else:
            n = len(in_spec)
            why = (
                f"{label} has {n} matching release{'s' if n != 1 else ''} but none with a "
                f"pure-Python or {self.env.best_platform_tag} wheel (newest match {in_spec[0]})"
            )
        return None, None, why

    def _hint(self, requested: str) -> str:
        if canonicalize_name(requested) in self.lock.packages:
            return ""
        owner = self.lock.import_map().get(requested)
        if owner and owner != canonicalize_name(requested):
            return f" (the import name {requested} belongs to the package {owner})"
        close = difflib.get_close_matches(
            canonicalize_name(requested), list(self.lock.packages), n=1, cutoff=0.8
        )
        return f" (did you mean {close[0]}?)" if close else ""

    # ---- extras --------------------------------------------------------------------
    def _check_extras(self, node: _Node, extras: set[str], requested: Sequence[_Pending]) -> None:
        """Fail on extras ``node`` does not provide, naming the requirements that asked."""
        unknown = sorted(extras - node.provides)
        if unknown:
            offered = ", ".join(sorted(node.provides)) or "none"
            askers = "; ".join(
                q.text
                for q in requested
                if {str(canonicalize_name(e)) for e in q.req.extras} & set(unknown)
            )
            raise ResolutionError(
                f"{node.pin} has no extra {', '.join(repr(e) for e in unknown)} "
                f"(it provides: {offered}); requested by {askers}"
            )

    def _extra_only(self, node: _Node, extras: set[str]) -> list[Requirement]:
        return [
            r
            for r in node.requires
            if r.marker is not None
            and not self.env.marker_ok(r.marker)
            and self.env.marker_ok(r.marker, frozenset(extras))
        ]

    def _add_extras(self, node: _Node, extras: set[str], requested: Sequence[_Pending]) -> None:
        if node.source != "distribution":
            self._check_extras(node, extras, requested)
            self._push_requires(node, self._extra_only(node, extras), extras)
            return
        if self.extras_policy == "ignore":
            self.warnings.append(
                f"extras [{', '.join(sorted(extras))}] on {node.pin} were ignored: it comes from "
                "the Pyodide distribution, where micropip installs only its lock dependencies "
                "(set packages.extras: install to add them)"
            )
            return
        entry = self.lock.get(node.name)
        assert entry is not None
        wheel = IndexFile(
            filename=entry.file_name,
            url=self.cdn_url + entry.file_name,
            sha256=entry.sha256,
            requires_python=None,
            yanked=False,
            yanked_reason=None,
            metadata=False,
            metadata_sha256=None,
            size=None,
        )
        node.requires, node.provides = parse_metadata(self.index.metadata(wheel))
        self._check_extras(node, extras, requested)
        self._push_requires(node, self._extra_only(node, extras), extras)


def resolve(
    requirements: Sequence[str],
    *,
    env: TargetEnvironment,
    lock: PyodideLock,
    index: IndexClient,
    extras_policy: ExtrasPolicy = "ignore",
    local_wheels: Sequence[LocalWheel] = (),
    cdn_url: str | None = None,
    workers: int = 8,
    prefer: Mapping[str, str] | None = None,
) -> Closure:
    """Resolve ``requirements`` (PEP 508 strings) plus every local wheel for ``env``.

    ``prefer`` maps index package names to versions to keep while they still qualify (rule
    3): ``lockfile.ensure_lock`` passes the locked ones when only a local or GitHub package
    changed, so the other pins do not move.

    Raises :class:`ResolutionError` when they cannot be satisfied, and :class:`HttpError`
    when an index cannot be reached and has no cached answer.
    """
    resolver = _Resolver(
        env=env,
        lock=lock,
        index=index,
        extras_policy=extras_policy,
        local_wheels=local_wheels,
        cdn_url=cdn_url or CDN_TEMPLATE.format(version=env.pyodide_version),
        workers=workers,
        prefer=prefer or {},
    )
    nodes = resolver.run(requirements)
    entries = tuple(
        ClosureEntry(
            name=n.name,
            version=n.version,
            source=n.source,
            file_name=n.file_name,
            url=n.url,
            path=n.path,
            sha256=n.sha256,
            depends=tuple(n.depends),
            origin=n.origin,
            commit=n.commit,
            index_url=n.index_url,
            content_sha256=n.content_sha256,
            metadata_sha256=n.metadata_sha256,
        )
        for n in sorted(nodes, key=lambda n: n.name)
    )
    return Closure(
        entries=entries,
        warnings=tuple(dict.fromkeys([*resolver.warnings, *index.warnings])),
        pyodide_version=env.pyodide_version,
        abi=env.abi,
    )
