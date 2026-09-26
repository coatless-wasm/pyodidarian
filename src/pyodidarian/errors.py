"""Exceptions raised by pyodidarian.

Every error a user can cause derives from :class:`PyodidarianError`, so a script can catch
one type. The CLI (P6b) maps these to exit code 1 and prints only the message.
"""

from __future__ import annotations

from collections.abc import Mapping


class PyodidarianError(Exception):
    """Base class for every error pyodidarian raises on purpose."""


class ConfigError(PyodidarianError):
    """``_pyodidarian.yml`` (or a settings update) is invalid.

    ``problems`` holds one line per problem; ``str(err)`` joins them under a heading.
    """

    def __init__(self, problems: list[str] | str, *, source: str = "_pyodidarian.yml") -> None:
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        self.source = source
        if len(self.problems) == 1:
            message = f"{source}: {self.problems[0]}"
        else:
            lines = "\n".join(f"  - {p}" for p in self.problems)
            message = f"{source} has {len(self.problems)} problems:\n{lines}"
        super().__init__(message)


class FilesError(PyodidarianError):
    """A file entry is missing, escapes the collection, or collides with another."""


class HttpError(PyodidarianError):
    """A download failed after retries. ``status`` is the HTTP status, or None for a
    network-level failure (DNS, refused connection, timeout, TLS). ``headers`` are the
    failing response's headers with lower-case names (empty when there was no response):
    GitHub's rate limit, for one, is a 403 told apart by ``x-ratelimit-remaining``."""

    def __init__(
        self,
        message: str,
        *,
        url: str,
        status: int | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.url = url
        self.status = status
        self.headers: dict[str, str] = dict(headers or {})


class EngineError(PyodidarianError):
    """The requested Pyodide version is not supported, or its runtime failed verification."""


class ResolutionError(PyodidarianError):
    """The requirements cannot be satisfied in the Pyodide environment."""


class LockError(PyodidarianError):
    """``pylock.pyodidarian.toml`` is missing, stale or unreadable."""


class BuildError(PyodidarianError):
    """A local or GitHub package could not be built into a pure-Python wheel."""
