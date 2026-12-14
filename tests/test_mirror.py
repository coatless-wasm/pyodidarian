import json
import re
from importlib import resources
from pathlib import Path

import jsonschema
import pytest

from pyodidarian import _output
from pyodidarian.errors import BuildError, ConfigError, FilesError
from pyodidarian.mirror import REPO_URL, collection_mirror
from tests.sitekit import page_config

SCHEMA = json.loads(
    (resources.files("pyodidarian") / "_vendor/exlibris/viewer-config.schema.json").read_text(
        encoding="utf-8"
    )
)


@pytest.fixture
def mirror_env(mini_runtime, pypi):
    mini_runtime.install()  # pypi's cached_lock wrote the real lock over the small one
    pypi.add("tabulate", "0.10.0", requires=("six",))
    return mini_runtime, pypi


def test_a_mirror_serves_micropip_from_a_static_index(tmp_path: Path, mirror_env) -> None:
    _, index = mirror_env
    result = collection_mirror(tmp_path / "m", packages=["tabulate", "numpy"])
    site = tmp_path / "m"
    assert result.output == site.resolve() and result.offline is True
    assert result.packages == (
        "micropip==0.11.1",
        "numpy==2.4.6",
        "six==1.17.0",
        "tabulate==0.10.0",
    )
    engine = site / "pyodide/314.0.8"
    lock = json.loads((engine / "pyodide-lock.json").read_text(encoding="utf-8"))
    assert sorted(lock["packages"]) == ["micropip", "numpy", "six", "tabulate"]
    page = (site / "simple/tabulate/index.html").read_text(encoding="utf-8")
    digest = index.sha256("tabulate-0.10.0-py3-none-any.whl")
    assert (
        f'<a href="../../pyodide/314.0.8/tabulate-0.10.0-py3-none-any.whl#sha256={digest}">' in page
    )
    # The link resolves, from the page, to the vendored wheel.
    link = re.search(r'href="([^"#]+)', page).group(1)
    assert (site / "simple/tabulate" / link).resolve().is_file()
    assert not (site / "simple/numpy").exists()  # distribution packages come from the lock
    config = page_config(site)
    jsonschema.Draft202012Validator(SCHEMA).validate(config)
    assert (
        config["packages"]
        == {"repo-url": REPO_URL}
        == {"repo-url": "./simple/{package_name}/index.html"}
    )
    assert config["share-links"] == "off"
    assert config["offline"] is True  # a mirror is always offline (parent spec)
    assert config["engine-base-url"] == "./pyodide/314.0.8/"
    rules = (site / "_headers").read_text(encoding="utf-8")
    # Sites on other origins may install from the mirror: its index and its wheels.
    assert "/simple/*\n  Cache-Control: no-cache\n  Access-Control-Allow-Origin: *" in rules
    assert (
        "/pyodide/314.0.8/*.whl\n  Cache-Control: public, max-age=31536000, immutable\n"
        "  Access-Control-Allow-Origin: *"
    ) in rules
    assert "Cross-Origin-Opener-Policy: same-origin" in rules
    assert (site / "sw.js").read_text(encoding="utf-8").startswith("// pyodidarian-sw (retired)")
    assert (site / "LICENSES/PACKAGES.md").is_file() and _output.is_site(site)


def test_share_links_can_be_opened(tmp_path: Path, mirror_env) -> None:
    collection_mirror(tmp_path / "m", share_links="open")
    assert page_config(tmp_path / "m")["share-links"] == "open"


def test_full_mode_vendors_the_whole_distribution(tmp_path: Path, mirror_env) -> None:
    mini, _ = mirror_env
    result = collection_mirror(tmp_path / "m", mode="full")
    names = sorted(p.split("==")[0] for p in result.packages)
    assert names == sorted(mini.packages)
    for data in mini.packages.values():
        assert (tmp_path / "m/pyodide/314.0.8" / data["file_name"]).is_file()
    # The lock spells pydantic's dependency "pydantic_core", as the real one does.
    lock = json.loads((tmp_path / "m/pyodide/314.0.8/pyodide-lock.json").read_text())
    assert lock["packages"]["pydantic"]["depends"] == ["pydantic_core"]
    assert re.search(
        r'"plotlyJs":"\./plotly\.[0-9a-f]{8}\.min\.js"', (tmp_path / "m/index.html").read_text()
    )


def test_failures_are_listed_and_nothing_is_written(tmp_path: Path, mirror_env) -> None:
    mini, _ = mirror_env
    for path in (mini.cache / "wheels").rglob("*.whl"):
        if path.name.startswith(("numpy-", "six-")):
            path.unlink()
    with pytest.raises(BuildError, match=r"could not vendor 2 package\(s\)") as info:
        collection_mirror(tmp_path / "m", packages=["numpy", "tabulate"])
    assert "numpy==2.4.6" in str(info.value) and "six==1.17.0" in str(info.value)
    assert not (tmp_path / "m").exists()


def test_the_destination_is_guarded(tmp_path: Path, mirror_env) -> None:
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine/notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(FilesError, match="was not written by pyodidarian"):
        collection_mirror(tmp_path / "mine")
    collection_mirror(tmp_path / "m")
    collection_mirror(tmp_path / "m")  # an earlier mirror may be replaced


def test_bad_arguments(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="mode must be packages or full"):
        collection_mirror(tmp_path / "m", mode="everything")
    with pytest.raises(ConfigError, match="share_links must be open, fixed or off"):
        collection_mirror(tmp_path / "m", share_links="closed")


def test_index_page_escapes_names() -> None:
    from pyodidarian._vendoring import VendoredWheel
    from pyodidarian.mirror import index_page
    from pyodidarian.resolver.resolve import ClosureEntry

    e = ClosureEntry("a", "1", "pypi", "a<b>-1-py3-none-any.whl", "u", None, "0" * 64, ())
    page = index_page("a", [VendoredWheel(e, Path("x"), "pyodide/1/a<b>.whl", "0" * 64)])
    assert "<b>" not in page and "a&lt;b&gt;" in page
