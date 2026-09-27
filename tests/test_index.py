import hashlib
import io
import zipfile

import pytest

from pyodidarian import _paths
from pyodidarian.errors import HttpError, ResolutionError
from pyodidarian.resolver import index as idx
from tests.fakeindex import FakeIndex, build_wheel


def test_json_page_parsing(fake_index: FakeIndex) -> None:
    fake_index.add("Tabulate", "0.10.0", requires_python=">=3.10")
    fake_index.add("tabulate", "0.9.0", yanked="broken")
    page = idx.IndexClient([fake_index.url]).project("TABULATE")
    assert page is not None
    assert page.name == "tabulate"
    assert page.index_url == fake_index.url
    first, second = page.files
    assert first.filename == "tabulate-0.10.0-py3-none-any.whl"
    assert first.url == f"{fake_index.server.url}/simple-files/{first.filename}"
    assert first.sha256 == fake_index.sha256(first.filename)
    assert first.requires_python == ">=3.10"
    assert first.metadata and first.metadata_sha256
    assert (second.yanked, second.yanked_reason) == (True, "broken")
    assert page.versions == ("0.10.0", "0.9.0")


def test_relative_urls_resolve_against_the_page(http_server) -> None:
    index = FakeIndex(http_server, relative_urls=True)
    name = index.add("humanize", "4.16.0")
    page = idx.IndexClient([index.url]).project("humanize")
    assert page.files[0].url == f"{http_server.url}/simple-files/{name}"


def test_html_page_parsing(http_server) -> None:
    index = FakeIndex(http_server, html=True)
    name = index.add("oldpy", "1.0", requires_python="<3.5", yanked="bad")
    page = idx.IndexClient([index.url]).project("oldpy")
    (f,) = page.files
    assert f.filename == name
    assert f.url == f"{http_server.url}/simple-files/{name}"
    assert f.sha256 == index.sha256(name)
    assert f.requires_python == "<3.5"
    assert (f.yanked, f.yanked_reason) == (True, "bad")
    assert f.metadata and f.metadata_sha256


def test_first_index_with_the_project_wins(http_server) -> None:
    first = FakeIndex(http_server, prefix="/one")
    second = FakeIndex(http_server, prefix="/two")
    first.add("shadow", "1.0")
    second.add("shadow", "9.0")
    second.add("private", "2.0")
    client = idx.IndexClient([first.url, second.url])
    assert client.project("shadow").index_url == first.url
    assert client.project("private").index_url == second.url
    assert client.project("nowhere") is None


def test_pages_are_cached_for_ten_minutes_then_revalidated(fake_index, http_server) -> None:
    fake_index.add("tabulate", "0.10.0")
    http_server.routes["/simple/tabulate/"].etag = '"v1"'
    idx.IndexClient([fake_index.url]).project("tabulate")
    idx.IndexClient([fake_index.url]).project("tabulate")  # fresh client, cache on disk
    page_hits = [p for p, _ in http_server.requests if p == "/simple/tabulate/"]
    assert len(page_hits) == 1
    client = idx.IndexClient([fake_index.url], ttl=0)
    assert client.project("tabulate") is not None
    last_path, last_headers = http_server.requests[-1]
    assert last_path == "/simple/tabulate/"
    assert last_headers["if-none-match"] == '"v1"'


def test_missing_projects_are_cached_too(fake_index, http_server) -> None:
    assert idx.IndexClient([fake_index.url]).project("ghost") is None
    assert idx.IndexClient([fake_index.url]).project("ghost") is None
    assert len(http_server.requests) == 1


def test_unreachable_index_uses_a_stale_page_with_a_warning(fake_index, http_server) -> None:
    fake_index.add("tabulate", "0.10.0")
    idx.IndexClient([fake_index.url]).project("tabulate")
    http_server.routes["/simple/tabulate/"].fail_times = 99
    client = idx.IndexClient([fake_index.url], ttl=0)
    assert client.project("tabulate") is not None
    label = idx.index_label(fake_index.url)
    assert client.warnings == [f"{label} could not be reached; using its cached page for tabulate"]


def test_unreachable_index_without_cache_raises(http_server) -> None:
    client = idx.IndexClient([http_server.url + "/down/"])
    http_server.route("/down/tabulate/", "", fail_times=99)
    with pytest.raises(HttpError):
        client.project("tabulate")


def test_labels() -> None:
    assert idx.index_label("https://pypi.org/simple/") == "PyPI"
    assert idx.index_label("https://pypi.org/simple") == "PyPI"
    assert idx.index_label("https://my.corp/simple/") == "my.corp/simple"


def test_metadata_prefers_pep658_and_caches_by_wheel_hash(fake_index, http_server) -> None:
    name = fake_index.add("seaborn", "0.13.2", requires=("numpy>=1.20", "pandas>=1.2"))
    client = idx.IndexClient([fake_index.url])
    f = client.project("seaborn").files[0]
    data = client.metadata(f)
    assert b"Requires-Dist: pandas>=1.2" in data
    assert (_paths.metadata_dir() / f"{f.sha256}.metadata").read_bytes() == data
    assert not any(p.endswith(name) for p, _ in http_server.requests)  # wheel never fetched
    before = len(http_server.requests)
    client.metadata(f)
    assert len(http_server.requests) == before


def test_metadata_falls_back_to_the_wheel(fake_index, http_server) -> None:
    name = fake_index.add("nometa", "1.0", requires=("six",), pep658=False)
    client = idx.IndexClient([fake_index.url])
    f = client.project("nometa").files[0]
    assert not f.metadata
    assert b"Requires-Dist: six" in client.metadata(f)
    assert (_paths.wheels_dir() / f.sha256 / name).is_file()


def test_metadata_hash_mismatch_is_an_error(fake_index, http_server) -> None:
    name = fake_index.add("liar", "1.0")
    http_server.routes[f"/simple-files/{name}.metadata"].body = b"Name: other\n"
    client = idx.IndexClient([fake_index.url])
    with pytest.raises(ResolutionError, match="failed its sha256 check"):
        client.metadata(client.project("liar").files[0])


def test_fetch_wheel_verifies_and_reuses(http_server) -> None:
    filename, data, _ = build_wheel("demo", "1.0")
    http_server.route("/w/" + filename, data)
    sha = hashlib.sha256(data).hexdigest()
    path = idx.fetch_wheel(http_server.url + "/w/" + filename, filename, sha)
    assert path == _paths.wheels_dir() / sha / filename
    idx.fetch_wheel(http_server.url + "/w/" + filename, filename, sha)
    assert len(http_server.requests) == 1


def test_metadata_from_wheel_needs_dist_info() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x/__init__.py", "")
    with pytest.raises(ResolutionError, match="has no .dist-info/METADATA"):
        idx.metadata_from_wheel(buf.getvalue(), "x.whl")


def test_an_unreachable_index_falls_through_to_the_next(http_server) -> None:
    down = http_server.url + "/down/"
    http_server.route("/down/tabulate/", "", fail_times=99)
    mirror = FakeIndex(http_server, prefix="/mirror")
    mirror.add("tabulate", "0.10.0")
    client = idx.IndexClient([down, mirror.url])
    assert client.project("tabulate").index_url == mirror.url
    assert client.warnings == [
        f"{idx.index_label(down)} could not be reached; tabulate came from "
        f"{idx.index_label(mirror.url)}"
    ]


@pytest.mark.parametrize("status", [401, 403, 407, 429])
def test_a_forbidden_first_index_falls_through(http_server, status: int) -> None:
    # A corporate proxy answering pypi.org with 403, or an index that wants credentials,
    # must not stop a configured internal mirror from answering.
    blocked = http_server.url + "/blocked/"
    http_server.route("/blocked/tabulate/", "", status=status)
    mirror = FakeIndex(http_server, prefix="/mirror")
    mirror.add("tabulate", "0.10.0")
    client = idx.IndexClient([blocked, mirror.url])
    assert client.project("tabulate").index_url == mirror.url
    assert client.warnings == [
        f"{idx.index_label(blocked)} refused the request (HTTP {status}); tabulate came from "
        f"{idx.index_label(mirror.url)}"
    ]


def test_a_forbidden_only_index_still_raises(http_server) -> None:
    http_server.route("/blocked/tabulate/", "", status=403)
    with pytest.raises(HttpError, match="HTTP 403"):
        idx.IndexClient([http_server.url + "/blocked/"]).project("tabulate")
