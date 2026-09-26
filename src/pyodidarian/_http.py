"""HTTP for every download pyodidarian makes: urllib only, no third-party client.

* 30 second timeout per request, up to 3 retries with exponential backoff (0.5 s, 1 s, 2 s)
  on network errors and on 408/425/429/5xx. Other 4xx statuses fail at once.
* ``User-Agent: pyodidarian/<version>``.
* ``download()`` streams to ``<dest>.part`` while hashing, resumes a partial file with a
  ``Range`` request, verifies the sha256 and only then renames into place.
* ``map_concurrent()`` fans work out over 8 threads and reports every failure instead of
  stopping at the first.
* An ``Authorization`` header is never forwarded to a redirect target.
"""

from __future__ import annotations

import hashlib
import http.client
import os
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from typing import Generic, TypeVar

from pyodidarian._version import __version__
from pyodidarian.errors import HttpError

TIMEOUT = 30.0
RETRIES = 3
BACKOFF = (0.5, 1.0, 2.0)
USER_AGENT = f"pyodidarian/{__version__}"
RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
CHUNK = 1 << 16

_sleep = time.sleep  # tests replace this so retries do not wait

T = TypeVar("T")
R = TypeVar("R")


@dataclass(frozen=True)
class Response:
    """A completed GET. ``status`` is 200-299 or 304; ``url`` is the final URL after
    redirects (resolve relative links against it); header names are lower-case."""

    url: str
    status: int
    headers: Mapping[str, str]
    body: bytes


def _request(
    url: str, headers: Mapping[str, str] | None, accept: str | None
) -> urllib.request.Request:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if accept:
        req.add_header("Accept", accept)
    for name, value in (headers or {}).items():
        if name.lower() == "authorization":
            req.add_unredirected_header(name, value)
        else:
            req.add_header(name, value)
    return req


def _lower(headers: Message | Mapping[str, str] | None) -> dict[str, str]:
    return {k.lower(): str(v) for k, v in (headers or {}).items()}


def _tls_hint(url: str, err: BaseException) -> HttpError:
    return HttpError(
        f"TLS certificate verification failed for {url} ({err}). If you use the python.org "
        "installer on macOS, run 'Install Certificates.command'; behind a proxy that re-signs "
        "traffic, point SSL_CERT_FILE at its CA bundle.",
        url=url,
    )


def _is_tls_failure(err: BaseException) -> bool:
    reason = getattr(err, "reason", err)
    return isinstance(reason, ssl.SSLCertVerificationError)


def _backoff(attempt: int) -> None:
    _sleep(BACKOFF[min(attempt, len(BACKOFF) - 1)])


def get(
    url: str,
    *,
    accept: str | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = TIMEOUT,
) -> Response:
    """GET ``url`` into memory. Raises :class:`HttpError` (``status`` set for HTTP errors,
    ``None`` for network failures) once retries are exhausted. 304 is returned, not raised."""
    last: HttpError | None = None
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.urlopen(_request(url, headers, accept), timeout=timeout) as resp:
                body = resp.read()
                return Response(
                    url=resp.geturl(),
                    status=resp.status,
                    headers={k.lower(): v for k, v in resp.headers.items()},
                    body=body,
                )
        except urllib.error.HTTPError as err:
            if err.code == 304:
                return Response(
                    url=err.url or url,
                    status=304,
                    headers=_lower(err.headers),
                    body=b"",
                )
            last = HttpError(
                f"GET {url} failed: HTTP {err.code} {err.reason}",
                url=url,
                status=err.code,
                headers=_lower(err.headers),
            )
            if err.code not in RETRY_STATUSES:
                raise last from None
        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
            http.client.HTTPException,
        ) as err:
            if _is_tls_failure(err):
                raise _tls_hint(url, err) from None
            reason = getattr(err, "reason", err)
            last = HttpError(f"GET {url} failed: {reason}", url=url)
        if attempt < RETRIES:
            _backoff(attempt)
    assert last is not None
    raise last


def download(
    url: str,
    dest: Path,
    *,
    sha256: str | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = TIMEOUT,
) -> str:
    """Stream ``url`` to ``dest`` and return the file's sha256 (hex).

    Bytes land in ``<dest>.part`` first. A leftover ``.part`` from an interrupted run is
    resumed with ``Range``; a server that ignores ``Range`` (200) restarts it from zero. When
    ``sha256`` is given, a mismatch deletes the partial file and raises; nothing is renamed
    into place unless it verified.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    last: HttpError | None = None
    for attempt in range(RETRIES + 1):
        offset = part.stat().st_size if part.exists() else 0
        digest = hashlib.sha256()
        if offset:
            with part.open("rb") as fh:
                for chunk in iter(lambda: fh.read(CHUNK), b""):
                    digest.update(chunk)
        extra = dict(headers or {})
        if offset:
            extra["Range"] = f"bytes={offset}-"
        try:
            with urllib.request.urlopen(_request(url, extra, None), timeout=timeout) as resp:
                if offset and resp.status != 206:
                    offset = 0
                    digest = hashlib.sha256()
                expected = resp.headers.get("Content-Length")
                received = 0
                with part.open("ab" if offset else "wb") as out:
                    for chunk in iter(lambda: resp.read(CHUNK), b""):
                        out.write(chunk)
                        digest.update(chunk)
                        received += len(chunk)
                # http.client does not raise when a connection closes early; check ourselves.
                if expected is not None and received < int(expected):
                    raise ConnectionError(f"connection closed after {received} of {expected} bytes")
        except urllib.error.HTTPError as err:
            if err.code == 416:
                part.unlink(missing_ok=True)
                last = HttpError(
                    f"GET {url}: server rejected the resume; restarting", url=url, status=416
                )
            else:
                last = HttpError(
                    f"GET {url} failed: HTTP {err.code} {err.reason}",
                    url=url,
                    status=err.code,
                    headers=_lower(err.headers),
                )
                if err.code not in RETRY_STATUSES:
                    raise last from None
        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
            http.client.HTTPException,
        ) as err:
            if _is_tls_failure(err):
                raise _tls_hint(url, err) from None
            reason = getattr(err, "reason", err)
            last = HttpError(f"GET {url} failed: {reason}", url=url)
        else:
            actual = digest.hexdigest()
            if sha256 and actual != sha256.lower():
                part.unlink(missing_ok=True)
                last = HttpError(
                    f"sha256 mismatch for {url}: expected {sha256.lower()}, got {actual}",
                    url=url,
                )
                if not offset:
                    raise last
            else:
                os.replace(part, dest)
                return actual
        if attempt < RETRIES:
            _backoff(attempt)
    assert last is not None
    raise last


@dataclass(frozen=True)
class Outcome(Generic[T, R]):
    """One item's result from :func:`map_concurrent`: exactly one of ``value``/``error``
    is meaningful (``error is None`` means success)."""

    item: T
    value: R | None
    error: BaseException | None

    @property
    def ok(self) -> bool:
        return self.error is None


def map_concurrent(
    fn: Callable[[T], R], items: Sequence[T], *, workers: int = 8
) -> list[Outcome[T, R]]:
    """Run ``fn`` over ``items`` on ``workers`` threads; results keep the input order.

    Exceptions are captured per item, never raised, so a caller can list every failure.
    Ctrl+C cancels the queued work and re-raises.
    """
    if not items:
        return []
    pool = ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))))
    interrupted = False
    try:
        futures = [pool.submit(fn, item) for item in items]
        outcomes: list[Outcome[T, R]] = []
        for item, fut in zip(items, futures, strict=True):
            try:
                outcomes.append(Outcome(item, fut.result(), None))
            except Exception as err:  # reported per item by design
                outcomes.append(Outcome(item, None, err))
        return outcomes
    except KeyboardInterrupt:
        interrupted = True
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    finally:
        if not interrupted:
            pool.shutdown(wait=True)
