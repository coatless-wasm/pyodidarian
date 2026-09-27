import inspect
from pathlib import Path

import pytest
from click.testing import CliRunner

import pyodidarian
from pyodidarian import cli
from pyodidarian.errors import ConfigError
from pyodidarian.inventory import Diagnosis, InventoryRow, Problem
from tests.sitekit import collection


@pytest.fixture
def run():
    runner = CliRunner()

    def invoke(*args: str, **kwargs):
        return runner.invoke(cli.cli, list(args), catch_exceptions=False, **kwargs)

    return invoke


@pytest.fixture
def calls(monkeypatch):
    """Replace the heavy functions the CLI calls; record their arguments."""
    seen: dict[str, tuple] = {}

    def fake(name, result=None):
        def record(*args, **kwargs):
            seen[name] = (args, kwargs)
            return result

        monkeypatch.setattr(cli, name, record)

    for name in (
        "bind",
        "reading_room",
        "circulate_via_github",
        "circulate_via_netlify",
        "collection_mirror",
        "clean_shelves",
        "pyodide_cache_info",
        "pyodide_cache_clear",
        "acquire_package",
        "withdraw_package",
        "acquire_file",
        "withdraw_file",
    ):
        fake(name)
    return seen


def test_every_public_function_has_a_command() -> None:
    commands = set(cli.cli.commands)
    functions = [
        n for n in pyodidarian.__all__ if inspect.isfunction(getattr(pyodidarian, n, None))
    ]
    for name in functions:
        if name in cli.NO_COMMAND:
            assert name.replace("_", "-") not in commands
        else:
            assert name.replace("_", "-") in commands, name


def test_version_and_help(run) -> None:
    assert run("--version").output.strip() == f"pyodidarian, version {pyodidarian.__version__}"
    result = run("--help")
    assert result.exit_code == 0 and "reading-room" in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["no-such-command"],
        ["bind", "--no-such-flag"],
        ["acquire-package"],
        ["catalog", ".", "--template", "cookbook"],
        ["reading-room", "--port", "0"],
        ["--quiet", "--verbose", "bind"],
        ["settings-set", "no-equals-sign"],
    ],
)
def test_usage_errors_exit_2(run, args) -> None:
    assert run(*args).exit_code == 2


def test_a_pyodidarian_error_exits_1_with_one_line(run, tmp_path: Path) -> None:
    result = run("bind", str(tmp_path))
    assert result.exit_code == 1
    assert "✗ " in result.output and "run `pyodidarian catalog`" in result.output
    assert "Traceback" not in result.output


def test_ctrl_c_exits_1(run, monkeypatch) -> None:
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "bind", interrupted)
    result = run("bind")
    assert result.exit_code == 1 and "Interrupted" in result.output


def test_catalog(run, tmp_path: Path) -> None:
    result = run("catalog", str(tmp_path / "c"), "--template", "data-analysis", "--no-detect")
    assert result.exit_code == 0
    assert (tmp_path / "c" / "_pyodidarian.yml").is_file()


def test_bind_flags(run, calls) -> None:
    assert run("bind").exit_code == 0
    assert calls["bind"] == (
        (".",),
        {"offline": None, "upgrade": False, "locked": False, "clean": None},
    )
    run("bind", "site", "--offline", "--locked", "--no-clean")
    assert calls["bind"] == (
        ("site",),
        {"offline": True, "upgrade": False, "locked": True, "clean": False},
    )
    run("bind", "--online", "--upgrade")
    assert calls["bind"][1]["offline"] is False and calls["bind"][1]["upgrade"] is True


def test_reading_room(run, calls) -> None:
    assert run("reading-room", "--watch", "--port", "8123", "--no-open").exit_code == 0
    assert calls["reading_room"] == (
        (".",),
        {"port": 8123, "watch": True, "block": True, "open_browser": False},
    )


def test_deploy_commands(run, calls) -> None:
    run("circulate-via-github", "--overwrite")
    assert calls["circulate_via_github"] == ((".",), {"overwrite": True})
    run("circulate-via-netlify")
    assert calls["circulate_via_netlify"] == ((".",), {"overwrite": False})


def test_mirror(run, calls) -> None:
    result = run(
        "collection-mirror",
        "m",
        "-p",
        "numpy",
        "-p",
        "tabulate",
        "--mode",
        "full",
        "--share-links",
        "open",
        "--pyodide-version",
        "314.0.2",
    )
    assert result.exit_code == 0
    assert calls["collection_mirror"] == (
        ("m",),
        {
            "packages": ["numpy", "tabulate"],
            "mode": "full",
            "share_links": "open",
            "pyodide_version": "314.0.2",
        },
    )


def test_package_and_file_commands(run, calls) -> None:
    run("acquire-package", "numpy", "seaborn", "-C", "proj")
    assert calls["acquire_package"] == (
        (["numpy", "seaborn"],),
        {"path": "proj", "source": "prebuilt"},
    )
    run("acquire-package", "./mypkg", "--source", "local")
    assert calls["acquire_package"][1]["source"] == "local"
    run("withdraw-package", "seaborn")
    assert calls["withdraw_package"] == ((["seaborn"],), {"path": "."})
    run("acquire-file", "app.py", "data/")
    assert calls["acquire_file"] == ((["app.py", "data/"],), {"path": "."})
    run("withdraw-file", "data/")
    assert calls["withdraw_file"] == ((["data/"],), {"path": "."})


def test_settings_round_trip(run, tmp_path: Path) -> None:
    root = collection(tmp_path / "c", "project:\n  name: c\n")
    assert (
        run(
            "settings-set", "build.output-dir=site", "repl.share-links=off", "-C", str(root)
        ).exit_code
        == 0
    )
    assert run("settings-get", "build.output-dir", "-C", str(root)).stdout.strip() == "site"
    assert run("settings-get", "repl.share-links", "-C", str(root)).stdout.strip() == "off"
    assert run("settings-get", "build.offline", "-C", str(root)).stdout.strip() == "false"
    assert run("settings-get", "files.include", "-C", str(root)).stdout.strip() == "[]"
    result = run("settings-get", "build.outptu-dir", "-C", str(root))
    # P6a's key check suggests the nearest key; the wording is the one webrarian shares.
    assert result.exit_code == 1 and "did you mean" in result.output.lower()
    settings = run("collection-settings", "-C", str(root)).stdout
    assert "output-dir: site" in settings and "share-links: 'off'" in settings


def test_listing_commands(run, tmp_path: Path) -> None:
    root = collection(
        tmp_path / "c",
        "project:\n  name: c\nfiles:\n  include: ['*.py']\npackages:\n  requirements: [numpy]\n",
        {"a.py": ""},
    )
    assert "- numpy" in run("collection-packages", "-C", str(root)).stdout
    files = run("collection-files", "-C", str(root)).stdout
    assert "files:\n- a.py" in files


def test_check_inventory_exits_1_when_something_is_unavailable(run, monkeypatch) -> None:
    rows = [InventoryRow("numpy", "distribution", "2.4.6", "x")]
    monkeypatch.setattr(cli, "check_inventory", lambda packages, path: rows)
    assert run("check-inventory", "numpy").exit_code == 0
    rows.append(InventoryRow("nope", "unavailable", None, "no"))
    assert run("check-inventory").exit_code == 1


def test_diagnose_exits_1_on_errors(run, monkeypatch) -> None:
    monkeypatch.setattr(cli, "diagnose_collection", lambda path: Diagnosis([]))
    assert run("diagnose-collection").exit_code == 0
    bad = Diagnosis([Problem("error", "config", "x")])
    monkeypatch.setattr(cli, "diagnose_collection", lambda path: bad)
    assert run("diagnose-collection").exit_code == 1


def test_collection_example_prints_the_path(run, tmp_path: Path) -> None:
    result = run("collection-example", "basic", str(tmp_path / "ex"))
    assert result.exit_code == 0 and result.stdout.strip() == str((tmp_path / "ex").resolve())


def test_cache_commands(run, calls) -> None:
    assert run("pyodide-cache-info").exit_code == 0
    assert run("pyodide-cache-clear", "314.0.2").exit_code == 0
    assert calls["pyodide_cache_clear"] == ((["314.0.2"],), {})
    assert run("pyodide-cache-clear", input="n\n").exit_code == 1  # asks before clearing all
    assert run("pyodide-cache-clear", "--yes").exit_code == 0
    assert calls["pyodide_cache_clear"] == ((None,), {})


def test_clean_shelves(run, calls) -> None:
    assert run("clean-shelves", "proj").exit_code == 0
    assert calls["clean_shelves"] == (("proj",), {})


def test_quiet_hides_success_lines(run, tmp_path: Path) -> None:
    root = collection(tmp_path / "c", "project:\n  name: c\n")
    result = run("--quiet", "settings-set", "project.description=hi", "-C", str(root))
    assert result.exit_code == 0 and "✓" not in result.output


def test_main_is_the_console_entry_point(monkeypatch) -> None:
    import tomllib

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts == {"pyodidarian": "pyodidarian.cli:main"}
    with pytest.raises(SystemExit) as info:
        cli.main(["--version"])
    assert info.value.code == 0
    # Arguments arrive as typed on every OS. On Windows click would glob, expanduser and
    # expandvars each one it reads from sys.argv, so "figures/*.png" would arrive as file names.
    forwarded: dict[str, object] = {}
    monkeypatch.setattr(cli.cli, "main", lambda **kwargs: forwarded.update(kwargs))
    cli.main()
    assert forwarded == {"args": None, "prog_name": "pyodidarian", "windows_expand_args": False}


def test_config_errors_from_commands_exit_1(run, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise ConfigError("`files.include` must be a list")

    monkeypatch.setattr(cli, "collection_settings", broken)
    result = run("collection-settings")
    assert result.exit_code == 1 and "`files.include` must be a list" in result.output
