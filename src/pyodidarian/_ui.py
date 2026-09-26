"""Status output shared by every command.

Lines go to stderr so stdout stays clean for data (``settings-get`` prints a value there).
Symbols: ``✓`` success, ``✗`` failure, ``!`` warning. Colour only when the stream is a TTY and
``NO_COLOR`` is unset or empty (https://no-color.org). When the stream cannot encode the
symbols (a legacy Windows code page), ASCII stand-ins are used instead of crashing.

Verbosity is process-wide: ``quiet`` hides success/info lines, ``verbose`` shows ``detail()``.
Warnings and failures always print.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Literal, TextIO

Verbosity = Literal["quiet", "normal", "verbose"]

_LOG = logging.getLogger("pyodidarian")
# Without a handler, logging's last-resort handler would print every warning a second time.
_LOG.addHandler(logging.NullHandler())
_state: dict[str, Verbosity] = {"verbosity": "normal"}

_SYMBOLS = {"success": "✓", "failure": "✗", "warning": "!", "info": "•"}
_ASCII = {"success": "+", "failure": "x", "warning": "!", "info": "-"}
_COLOURS = {"success": "32", "failure": "31", "warning": "33", "info": "36"}


def set_verbosity(level: Verbosity) -> None:
    """Set how much status output is printed (the CLI's ``--quiet`` / ``--verbose``)."""
    if level not in ("quiet", "normal", "verbose"):
        raise ValueError(f"verbosity must be quiet, normal or verbose, not {level!r}")
    _state["verbosity"] = level
    _LOG.setLevel(logging.DEBUG if level == "verbose" else logging.WARNING)


def get_verbosity() -> Verbosity:
    return _state["verbosity"]


def _stream() -> TextIO:
    return sys.stderr


def _use_colour(stream: TextIO) -> bool:
    if os.environ.get("NO_COLOR", ""):
        return False
    isatty = getattr(stream, "isatty", None)
    return bool(isatty and isatty())


def _encoding(stream: TextIO) -> str:
    """The stream's text encoding, or ``ascii`` when it has none Python can encode with."""
    encoding = getattr(stream, "encoding", None) or "ascii"
    try:
        "".encode(encoding)
    except LookupError:  # an unknown codec name, or a non-text codec such as rot13
        return "ascii"
    return encoding


def _symbol(kind: str, stream: TextIO) -> str:
    symbol = _SYMBOLS[kind]
    try:
        symbol.encode(_encoding(stream))
    except UnicodeEncodeError:
        return _ASCII[kind]
    return symbol


def _safe(text: str, stream: TextIO) -> str:
    encoding = _encoding(stream)
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return text.encode(encoding, errors="replace").decode(encoding)
    return text


def _emit(kind: str, message: str) -> None:
    stream = _stream()
    symbol = _symbol(kind, stream)
    if _use_colour(stream):
        symbol = f"\033[{_COLOURS[kind]}m{symbol}\033[0m"
    stream.write(f"{symbol} {_safe(message, stream)}\n")
    stream.flush()


def success(message: str) -> None:
    """``✓ message`` unless quiet."""
    if _state["verbosity"] != "quiet":
        _emit("success", message)


def info(message: str) -> None:
    """``• message`` unless quiet."""
    if _state["verbosity"] != "quiet":
        _emit("info", message)


def warning(message: str) -> None:
    """``! message``, always."""
    _emit("warning", message)
    _LOG.warning(message)


def failure(message: str) -> None:
    """``✗ message``, always."""
    _emit("failure", message)


def detail(message: str) -> None:
    """Indented line shown only with ``--verbose``; also sent to the ``pyodidarian`` logger."""
    _LOG.debug(message)
    if _state["verbosity"] == "verbose":
        stream = _stream()
        stream.write(f"  {_safe(message, stream)}\n")
        stream.flush()


def human_size(n_bytes: int) -> str:
    """``1536`` -> ``'1.5 KB'``. Decimal units, one decimal place above bytes."""
    if n_bytes < 1000:
        return f"{n_bytes} B"
    value = float(n_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1000.0
        if round(value, 1) < 1000 or unit == "TB":
            return f"{value:.1f} {unit}"
    raise AssertionError("unreachable")
