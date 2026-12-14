"""The Pyodide target: marker environment and wheel tags for one Pyodide version.

Python versions come from the version table: a lock's info.python can lag the runtime
(314.0.2's says 3.14.0 while its runtime reports 3.14.2). The platform comes from the lock.
Tags emulate micropip 0.11.1's ``sys_tags()``: CPython tags for ``cp3XY`` over the platforms
``pyemscripten_<abi>_wasm32``, ``pyodide_<abi>_wasm32`` and ``emscripten_<x>_<y>_<z>_wasm32``,
then the pure tags.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from packaging.markers import Marker
from packaging.tags import Tag, compatible_tags, cpython_tags
from packaging.utils import InvalidWheelFilename, parse_wheel_filename
from packaging.version import Version

from pyodidarian.engine import PyodideVersion
from pyodidarian.resolver.pyodide_lock import PyodideLock

PLATFORM_VERSION = "#1"  # platform.version() in Pyodide 314.0.2, 314.0.7 and 314.0.8


@dataclass(frozen=True)
class TargetEnvironment:
    pyodide_version: str
    python_full: str  # "3.14.2"
    abi: str  # "2026_0"
    platform: str  # "emscripten_5_0_3"

    @property
    def python(self) -> Version:
        return Version(self.python_full)

    @property
    def python_short(self) -> str:
        return f"{self.python.major}.{self.python.minor}"

    @property
    def best_platform_tag(self) -> str:
        """The tag named in error messages, e.g. ``cp314-pyemscripten_2026_0_wasm32``."""
        return f"cp{self.python.major}{self.python.minor}-pyemscripten_{self.abi}_wasm32"

    @cached_property
    def markers(self) -> dict[str, str]:
        release = self.platform.removeprefix("emscripten_").replace("_", ".")
        return {
            "implementation_name": "cpython",
            "implementation_version": self.python_full,
            "os_name": "posix",
            "platform_machine": "wasm32",
            "platform_release": release,
            "platform_system": "Emscripten",
            "platform_version": PLATFORM_VERSION,
            "python_full_version": self.python_full,
            "platform_python_implementation": "CPython",
            "python_version": self.python_short,
            "sys_platform": "emscripten",
        }

    @cached_property
    def tags(self) -> dict[Tag, int]:
        """Supported tags -> priority (lower is better)."""
        py = self.python
        platforms = [
            f"pyemscripten_{self.abi}_wasm32",
            f"pyodide_{self.abi}_wasm32",
            f"{self.platform}_wasm32",
        ]
        interpreter = f"cp{py.major}{py.minor}"
        ordered = [
            *cpython_tags((py.major, py.minor), [interpreter], platforms),
            *compatible_tags((py.major, py.minor), interpreter, platforms),
        ]
        priorities: dict[Tag, int] = {}
        for tag in ordered:
            priorities.setdefault(tag, len(priorities))
        return priorities

    def marker_ok(self, marker: Marker | None, extras: frozenset[str] = frozenset()) -> bool:
        """Does ``marker`` hold here, for no extra or for any of ``extras``?"""
        if marker is None:
            return True
        return any(
            marker.evaluate({**self.markers, "extra": extra}) for extra in ("", *sorted(extras))
        )

    def wheel_priority(self, filename: str) -> int | None:
        """Best priority among the wheel's tags, or None when it cannot install here."""
        try:
            _, _, _, tags = parse_wheel_filename(filename)
        except (InvalidWheelFilename, ValueError):
            return None
        found = [self.tags[t] for t in tags if t in self.tags]
        return min(found) if found else None


def target_environment(version: PyodideVersion, lock: PyodideLock) -> TargetEnvironment:
    return TargetEnvironment(
        pyodide_version=version.version,
        python_full=version.python,
        abi=version.abi,
        platform=lock.platform,
    )
