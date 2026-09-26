import io

import pytest

from pyodidarian import _ui


class FakeStream(io.StringIO):
    def __init__(self, *, tty: bool = False, encoding: str = "utf-8") -> None:
        super().__init__()
        self._tty = tty
        self._encoding = encoding

    def isatty(self) -> bool:
        return self._tty

    @property
    def encoding(self) -> str:  # type: ignore[override]
        return self._encoding


@pytest.fixture
def stream(monkeypatch: pytest.MonkeyPatch) -> FakeStream:
    s = FakeStream()
    monkeypatch.setattr(_ui, "_stream", lambda: s)
    monkeypatch.delenv("NO_COLOR", raising=False)
    _ui.set_verbosity("normal")
    yield s
    _ui.set_verbosity("normal")


def test_symbols_without_colour_when_not_a_tty(stream: FakeStream) -> None:
    _ui.success("built")
    _ui.failure("broke")
    _ui.warning("careful")
    assert stream.getvalue() == "✓ built\n✗ broke\n! careful\n"


def test_colour_only_on_a_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    tty = FakeStream(tty=True)
    monkeypatch.setattr(_ui, "_stream", lambda: tty)
    monkeypatch.delenv("NO_COLOR", raising=False)
    _ui.success("built")
    assert tty.getvalue() == "\033[32m✓\033[0m built\n"


def test_no_color_disables_colour_on_a_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    tty = FakeStream(tty=True)
    monkeypatch.setattr(_ui, "_stream", lambda: tty)
    monkeypatch.setenv("NO_COLOR", "1")
    _ui.success("built")
    assert tty.getvalue() == "✓ built\n"


def test_legacy_code_page_gets_ascii_symbols(monkeypatch: pytest.MonkeyPatch) -> None:
    cp = FakeStream(encoding="cp1252")
    monkeypatch.setattr(_ui, "_stream", lambda: cp)
    _ui.success("Loading Python…")
    _ui.failure("broke")
    # '…' exists in cp1252; '✓'/'✗' do not.
    assert cp.getvalue() == "+ Loading Python…\nx broke\n"


def test_unencodable_message_is_replaced_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    ascii_stream = FakeStream(encoding="ascii")
    monkeypatch.setattr(_ui, "_stream", lambda: ascii_stream)
    _ui.warning("naïve ✓")
    assert ascii_stream.getvalue() == "! na?ve ?\n"

    # A stream wrapper that reports a codec Python does not know is treated as ASCII.
    unknown = FakeStream(encoding="no-such-codec")
    monkeypatch.setattr(_ui, "_stream", lambda: unknown)
    _ui.failure("naïve broke")
    assert unknown.getvalue() == "x na?ve broke\n"


def test_quiet_hides_success_and_info_but_not_warnings(stream: FakeStream) -> None:
    _ui.set_verbosity("quiet")
    _ui.success("hidden")
    _ui.info("hidden")
    _ui.warning("shown")
    _ui.failure("shown too")
    assert stream.getvalue() == "! shown\n✗ shown too\n"


def test_detail_only_when_verbose(stream: FakeStream) -> None:
    _ui.detail("hidden")
    _ui.set_verbosity("verbose")
    _ui.detail("shown")
    assert stream.getvalue() == "  shown\n"


def test_warning_is_not_printed_twice_by_logging(
    stream: FakeStream, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    # pytest puts handlers on the root logger, which would hide logging's last-resort
    # handler; stop propagation so the logger sees what it sees in a plain process.
    monkeypatch.setattr(_ui._LOG, "propagate", False)
    _ui.warning("once")
    assert capsys.readouterr().err == ""
    assert stream.getvalue() == "! once\n"


def test_bad_verbosity_rejected() -> None:
    with pytest.raises(ValueError, match="quiet, normal or verbose"):
        _ui.set_verbosity("loud")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("n", "text"),
    [(0, "0 B"), (999, "999 B"), (1536, "1.5 KB"), (999_999, "1.0 MB"), (38_000_000, "38.0 MB")],
)
def test_human_size(n: int, text: str) -> None:
    assert _ui.human_size(n) == text
