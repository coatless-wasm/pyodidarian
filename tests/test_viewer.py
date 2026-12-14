import json
from importlib import resources

import jsonschema
import pytest

from pyodidarian import viewer

VENDOR = resources.files("pyodidarian") / "_vendor" / "exlibris"
SCHEMA = json.loads((VENDOR / "viewer-config.schema.json").read_text(encoding="utf-8"))


def validate(wire: dict) -> None:
    jsonschema.Draft202012Validator(SCHEMA).validate(wire)


def full_config() -> viewer.ViewerConfig:
    return viewer.ViewerConfig(
        engine_version="314.0.8",
        project_name="fuel-economy",
        panels=viewer.WirePanels(files=False, environment=True),
        engine_base_url="./pyodide/314.0.8/",
        packages=viewer.WirePackages(
            install=("numpy", "tabulate==0.10.0", "wheels/ab12cd34/greeter-0.1.0-py3-none-any.whl")
        ),
        files=(
            viewer.WireFile("app.py", "/home/pyodide/app.py", "vfs-files/app.py", is_entry=True),
            viewer.WireFile(
                "data/my data #1.csv",
                "/home/pyodide/data/my data #1.csv",
                viewer.fetch_path("data/my data #1.csv"),
            ),
        ),
        mount_point="/home/pyodide",
        auto_open=("/home/pyodide/app.py",),
        auto_run=("/home/pyodide/app.py",),
        startup_script="/home/pyodide/setup.py",
        share_links="fixed",
    )


def test_wire_config_is_kebab_case_and_valid() -> None:
    wire = full_config().to_wire()
    validate(wire)
    assert wire["schema-version"] == 1
    assert wire["engine"] == "pyodide"
    assert wire["share-links"] == "fixed"
    assert wire["offline"] is False
    assert wire["panels"] == {
        "editor": True,
        "terminal": True,
        "files": False,
        "plot": True,
        "environment": True,  # its own setting, not a copy of `files` (M66)
    }
    assert wire["files"][0] == {
        "name": "app.py",
        "vfs-path": "/home/pyodide/app.py",
        "fetch-path": "vfs-files/app.py",
        "is-entry": True,
    }
    assert "is-entry" not in wire["files"][1]
    assert "__VIEWER_ALLOW_URL_OVERRIDE__" not in json.dumps(wire)


def test_minimal_wire_config_is_valid() -> None:
    wire = viewer.ViewerConfig(engine_version="314.0.8", project_name="bare").to_wire()
    validate(wire)
    assert "packages" not in wire and "startup-script" not in wire and "auto-open" not in wire
    assert wire["files"] == [] and wire["auto-run"] == [] and wire["share-links"] == "open"
    assert wire["offline"] is False


def test_mirror_wire_config_carries_the_index_template() -> None:
    wire = viewer.ViewerConfig(
        engine_version="314.0.8",
        project_name="mirror",
        engine_base_url="./pyodide/314.0.8/",
        packages=viewer.WirePackages(repo_url="./simple/{package_name}/index.html"),
        share_links="off",
        offline=True,
    ).to_wire()
    validate(wire)
    assert wire["packages"] == {"repo-url": "./simple/{package_name}/index.html"}
    assert wire["offline"] is True  # a mirror never asks another origin


def test_an_online_config_names_the_extra_indexes() -> None:
    # Parent spec, "Offline sites and share links": online, a visitor's own micropip.install()
    # searches PyPI and then packages.index-urls, the indexes bind() resolved against.
    wire = viewer.ViewerConfig(
        engine_version="314.0.8",
        project_name="extra",
        packages=viewer.WirePackages(
            install=("tabulate==0.10.0",), repos=("https://pypi.example.org/simple/",)
        ),
    ).to_wire()
    validate(wire)
    assert wire["packages"] == {
        "install": ["tabulate==0.10.0"],
        "repos": ["https://pypi.example.org/simple/"],
    }


def test_schema_rejects_what_exlibris_would_reject() -> None:
    wire = full_config().to_wire()
    wire["allow-url-override"] = True
    with pytest.raises(jsonschema.ValidationError):
        validate(wire)


@pytest.mark.parametrize(
    ("name", "url"),
    [
        ("app.py", "vfs-files/app.py"),
        ("data/my data #1.csv", "vfs-files/data/my%20data%20%231.csv"),
        ("q?.py", "vfs-files/q%3F.py"),
        ("100%.txt", "vfs-files/100%25.txt"),
        ("été/café.py", "vfs-files/%C3%A9t%C3%A9/caf%C3%A9.py"),
    ],
)
def test_fetch_paths_are_percent_encoded_per_segment(name: str, url: str) -> None:
    assert viewer.fetch_path(name) == url


def test_inline_config_cannot_break_out_of_its_script() -> None:
    hostile = "</script><script>alert(1)</script> & \u2028\u2029"
    config = viewer.ViewerConfig(engine_version="314.0.8", project_name=hostile)
    tag = viewer.config_script(config)
    body = tag.removeprefix("<script>window.__VIEWER_CONFIG__=").removesuffix(";</script>")
    assert "<" not in body and ">" not in body and "&" not in body
    assert "\u2028" not in body and "\u2029" not in body
    assert json.loads(body)["project-name"] == hostile  # the escapes read back unchanged


def test_offline_global_names_the_plotly_file() -> None:
    assert viewer.offline_script("./plotly.0123abcd.min.js") == (
        '<script>window.__VIEWER_OFFLINE__={"plotlyJs":"./plotly.0123abcd.min.js"};</script>'
    )


def test_inline_global_rejects_other_names() -> None:
    with pytest.raises(ValueError, match="not a page global"):
        viewer.inline_global("alert(1)//", {})


def test_persist_edits_is_always_on_the_wire() -> None:
    kept = viewer.ViewerConfig(engine_version="314.0.8", project_name="kept").to_wire()
    validate(kept)
    assert kept["persist-edits"] is True
    fresh = viewer.ViewerConfig(
        engine_version="314.0.8", project_name="fresh", persist_edits=False
    ).to_wire()
    validate(fresh)
    assert fresh["persist-edits"] is False


def test_theme_is_on_the_wire_only_when_the_site_is_pinned() -> None:
    # Absent, exlibris leaves the scheme to each visitor and shows its Settings gear.
    auto = viewer.ViewerConfig(engine_version="314.0.8", project_name="a").to_wire()
    assert "theme" not in auto
    for theme in ("light", "dark"):
        wire = viewer.ViewerConfig(
            engine_version="314.0.8", project_name="p", theme=theme
        ).to_wire()
        validate(wire)
        assert wire["theme"] == theme


def test_micropip_index_urls_lose_a_trailing_slash() -> None:
    # micropip 0.11.1 builds f"{url}/{name}/" for an index URL without {package_name}, so
    # ".../simple/" would become ".../simple//tabulate/", which a static host need not serve.
    assert viewer.micropip_index_url("https://m.example/simple/") == "https://m.example/simple"
    assert viewer.micropip_index_url("https://m.example/simple") == "https://m.example/simple"
    template = "https://m.example/simple/{package_name}/index.html"
    assert viewer.micropip_index_url(template) == template
