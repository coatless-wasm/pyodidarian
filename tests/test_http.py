import hashlib
import socket
import ssl
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from pyodidarian import _http
from pyodidarian.errors import HttpError


def test_get_returns_body_final_url_and_lowercase_headers(http_server) -> None:
    http_server.route("/a", "hello", headers={"Content-Type": "text/plain"})
    resp = _http.get(http_server.url + "/a")
    assert resp.status == 200
    assert resp.body == b"hello"
    assert resp.url == http_server.url + "/a"
    assert resp.headers["content-type"] == "text/plain"


def test_get_sends_user_agent_and_accept(http_server) -> None:
    http_server.route("/a", "x")
    _http.get(http_server.url + "/a", accept="application/vnd.pypi.simple.v1+json")
    _, headers = http_server.requests[-1]
    assert headers["user-agent"] == f"pyodidarian/{_http.__version__}"
    assert headers["accept"] == "application/vnd.pypi.simple.v1+json"


def test_get_retries_server_errors_then_succeeds(http_server) -> None:
    route = http_server.route("/flaky", "ok", fail_times=3)
    assert _http.get(http_server.url + "/flaky").body == b"ok"
    assert route.hits == 4


def test_get_gives_up_after_three_retries(http_server) -> None:
    route = http_server.route("/down", "never", fail_times=10)
    with pytest.raises(HttpError) as info:
        _http.get(http_server.url + "/down")
    assert info.value.status == 503
    assert route.hits == 4


def test_get_does_not_retry_404(http_server) -> None:
    with pytest.raises(HttpError) as info:
        _http.get(http_server.url + "/missing")
    assert info.value.status == 404
    assert len(http_server.requests) == 1


def test_http_errors_keep_the_response_headers(http_server, tmp_path: Path) -> None:
    # GitHub's rate limit is a 403 that only its headers tell apart.
    http_server.route("/limited", "", status=403, headers={"X-RateLimit-Remaining": "0"})
    for fetch in (
        lambda: _http.get(http_server.url + "/limited"),
        lambda: _http.download(http_server.url + "/limited", tmp_path / "x"),
    ):
        with pytest.raises(HttpError) as info:
            fetch()
        assert info.value.status == 403
        assert info.value.headers["x-ratelimit-remaining"] == "0"


def test_get_returns_304_for_matching_etag(http_server) -> None:
    http_server.route("/page", "body", etag='"v1"')
    resp = _http.get(http_server.url + "/page", headers={"If-None-Match": '"v1"'})
    assert resp.status == 304
    assert resp.body == b""


def test_network_failure_has_no_status() -> None:
    with pytest.raises(HttpError) as info:
        _http.get("https://pypi.invalid/simple/")
    assert info.value.status is None
    assert "pypi.invalid" in str(info.value)


def test_authorization_is_not_forwarded_on_redirect() -> None:
    req = _http._request("https://api.github.com/x", {"Authorization": "Bearer t"}, None)
    assert req.unredirected_hdrs == {"Authorization": "Bearer t"}
    assert "Authorization" not in req.headers


def test_tls_failure_explains_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args, **kwargs):
        raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "unable to get local issuer"))

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(HttpError, match="Install Certificates.command"):
        _http.get("https://pypi.org/simple/")


def test_download_verifies_and_renames(http_server, tmp_path: Path) -> None:
    data = b"wheel-bytes" * 1000
    http_server.route("/w.whl", data)
    dest = tmp_path / "sub" / "w.whl"
    digest = _http.download(
        http_server.url + "/w.whl", dest, sha256=hashlib.sha256(data).hexdigest()
    )
    assert digest == hashlib.sha256(data).hexdigest()
    assert dest.read_bytes() == data
    assert not (tmp_path / "sub" / "w.whl.part").exists()


def test_download_hash_mismatch_leaves_nothing(http_server, tmp_path: Path) -> None:
    http_server.route("/w.whl", b"tampered")
    dest = tmp_path / "w.whl"
    with pytest.raises(HttpError, match="sha256 mismatch"):
        _http.download(http_server.url + "/w.whl", dest, sha256="0" * 64)
    assert not dest.exists()
    assert not (tmp_path / "w.whl.part").exists()


def test_download_resumes_a_partial_file(http_server, tmp_path: Path) -> None:
    data = bytes(range(256)) * 400
    http_server.route("/big", data, ranges=True)
    dest = tmp_path / "big"
    (tmp_path / "big.part").write_bytes(data[:5000])
    digest = _http.download(http_server.url + "/big", dest, sha256=hashlib.sha256(data).hexdigest())
    assert digest == hashlib.sha256(data).hexdigest()
    assert http_server.requests[-1][1]["range"] == "bytes=5000-"
    assert dest.read_bytes() == data


def test_download_restarts_when_server_ignores_range(http_server, tmp_path: Path) -> None:
    data = b"abcdef" * 100
    http_server.route("/big", data, ranges=False)
    (tmp_path / "big.part").write_bytes(b"garbage")
    _http.download(http_server.url + "/big", tmp_path / "big")
    assert (tmp_path / "big").read_bytes() == data


def test_download_recovers_from_a_dropped_connection(http_server, tmp_path: Path) -> None:
    data = b"0123456789" * 1000
    http_server.route("/drop", data, ranges=True, truncate_first=3000)
    digest = _http.download(
        http_server.url + "/drop", tmp_path / "drop", sha256=hashlib.sha256(data).hexdigest()
    )
    assert digest == hashlib.sha256(data).hexdigest()
    assert (tmp_path / "drop").read_bytes() == data


def test_map_concurrent_keeps_order_and_collects_errors() -> None:
    def work(n: int) -> int:
        if n == 3:
            raise ValueError("three")
        return n * 10

    outcomes = _http.map_concurrent(work, [1, 2, 3, 4])
    assert [o.item for o in outcomes] == [1, 2, 3, 4]
    assert [o.value for o in outcomes if o.ok] == [10, 20, 40]
    failed = [o for o in outcomes if not o.ok]
    assert len(failed) == 1 and str(failed[0].error) == "three"


def test_map_concurrent_empty() -> None:
    assert _http.map_concurrent(lambda x: x, []) == []


def test_unit_tests_cannot_reach_the_network() -> None:
    with pytest.raises(socket.gaierror, match="network disabled"):
        socket.getaddrinfo("pypi.org", 443)
