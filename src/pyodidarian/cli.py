"""The ``pyodidarian`` command: one subcommand per public function, in kebab case.

Exit codes: 0 for success, 1 for a failure (a pyodidarian error, an unavailable package, a
diagnosis with errors, Ctrl+C), 2 for a usage error. Status lines go to stderr; data a script
may want (``settings-get``, ``collection-settings``, ``collection-example``) goes to stdout.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

import click
import yaml

from pyodidarian import _ui
from pyodidarian._version import __version__
from pyodidarian.bind import bind
from pyodidarian.collection import (
    TEMPLATES,
    Template,
    catalog,
    collection_example,
    collection_settings,
    settings_get,
    settings_set,
)
from pyodidarian.config import ShareLinks, check_key, normalize_key, parse_assignment
from pyodidarian.deploy import circulate_via_github, circulate_via_netlify
from pyodidarian.errors import PyodidarianError
from pyodidarian.files import acquire_file, collection_files, withdraw_file
from pyodidarian.inventory import check_inventory, diagnose_collection
from pyodidarian.maintenance import clean_shelves, pyodide_cache_clear, pyodide_cache_info
from pyodidarian.mirror import MirrorMode, collection_mirror
from pyodidarian.packages import (
    PackageSource,
    acquire_package,
    collection_packages,
    withdraw_package,
)
from pyodidarian.serve import reading_room

# Public functions without a command, and why (the design spec's API table).
NO_COMMAND = {
    "collection_root": "a helper for scripts; `pyodidarian collection-settings` shows the root",
    "is_collection": "a helper for scripts",
    "reading_room_close": "a room lives in the process that started it; press Ctrl+C there",
}


class _Group(click.Group):
    """Maps pyodidarian's errors to exit code 1 with a one-line message, not a traceback."""

    def invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except PyodidarianError as err:
            _ui.failure(str(err))
            ctx.exit(1)
        except KeyboardInterrupt:
            _ui.failure("Interrupted")
            ctx.exit(1)


def _dump(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list, tuple)):
        data = list(value) if isinstance(value, tuple) else value
        return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).rstrip("\n")
    return "" if value is None else str(value)


_path_option = click.option(
    "--path",
    "-C",
    "path",
    default=".",
    show_default=True,
    help="The collection (any directory inside it).",
)


@click.group(cls=_Group, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="pyodidarian")
@click.option("--quiet", "-q", is_flag=True, help="Only warnings and errors.")
@click.option("--verbose", "-v", is_flag=True, help="Also print details.")
def cli(quiet: bool, verbose: bool) -> None:
    """Bundle Python files and packages into a static site that runs in the browser."""
    if quiet and verbose:
        raise click.UsageError("--quiet and --verbose cannot be combined")
    _ui.set_verbosity("quiet" if quiet else "verbose" if verbose else "normal")


@cli.command("catalog")
@click.argument("path", default=".")
@click.option("--template", type=click.Choice(TEMPLATES), default="minimal", show_default=True)
@click.option("--package", "-p", "packages", multiple=True, help="A requirement to add.")
@click.option("--no-detect", is_flag=True, help="Do not scan the directory for packages.")
def catalog_cmd(path: str, template: str, packages: tuple[str, ...], no_detect: bool) -> None:
    """Start a collection in PATH."""
    catalog(path, template=cast(Template, template), packages=list(packages), detect=not no_detect)


@cli.command("acquire-package")
@click.argument("packages", nargs=-1, required=True)
@click.option(
    "--source",
    type=click.Choice(["prebuilt", "local", "github"]),
    default="prebuilt",
    show_default=True,
)
@_path_option
def acquire_package_cmd(packages: tuple[str, ...], source: str, path: str) -> None:
    """Add packages (requirements, local directories or owner/repo[@ref])."""
    acquire_package(list(packages), path=path, source=cast(PackageSource, source))


@cli.command("withdraw-package")
@click.argument("packages", nargs=-1, required=True)
@_path_option
def withdraw_package_cmd(packages: tuple[str, ...], path: str) -> None:
    """Remove packages."""
    withdraw_package(list(packages), path=path)


@cli.command("acquire-file")
@click.argument("paths", nargs=-1, required=True)
@_path_option
def acquire_file_cmd(paths: tuple[str, ...], path: str) -> None:
    """Include files, directories or glob patterns."""
    acquire_file(list(paths), path=path)


@cli.command("withdraw-file")
@click.argument("paths", nargs=-1, required=True)
@_path_option
def withdraw_file_cmd(paths: tuple[str, ...], path: str) -> None:
    """Stop including files, directories or patterns."""
    withdraw_file(list(paths), path=path)


@cli.command("collection-packages")
@_path_option
def collection_packages_cmd(path: str) -> None:
    """List the collection's packages."""
    p = collection_packages(path)
    click.echo(
        _dump(
            {
                "requirements": list(p.requirements),
                "from-file": list(p.from_file),
                "local": list(p.local),
                "github": list(p.github),
                "index-urls": list(p.index_urls),
                "extras": p.extras,
            }
        )
    )


@cli.command("collection-files")
@_path_option
def collection_files_cmd(path: str) -> None:
    """List the files the site includes."""
    f = collection_files(path)
    click.echo(
        _dump(
            {
                "include": list(f.include),
                "exclude": list(f.exclude),
                "mount-point": f.mount_point,
                "files": list(f.files),
                "unmatched": list(f.unmatched),
            }
        )
    )


@cli.command("collection-settings")
@_path_option
def collection_settings_cmd(path: str) -> None:
    """Print every effective setting."""
    click.echo(_dump(collection_settings(path).to_dict()))


@cli.command("settings-get")
@click.argument("key")
@_path_option
def settings_get_cmd(key: str, path: str) -> None:
    """Print one setting (such as build.output-dir)."""
    check_key(normalize_key(key))
    click.echo(_dump(settings_get(collection_settings(path), key)))


@cli.command("settings-set")
@click.argument("assignments", nargs=-1, required=True)
@_path_option
def settings_set_cmd(assignments: tuple[str, ...], path: str) -> None:
    """Change settings given as KEY=VALUE; a blank VALUE restores the default."""
    updates = {}
    for text in assignments:
        if "=" not in text:
            raise click.BadParameter(f"{text!r} is not KEY=VALUE", param_hint="ASSIGNMENTS")
        key, value = parse_assignment(text)
        updates[key] = value
    settings_set(path, updates)


@cli.command("bind")
@click.argument("path", default=".")
@click.option(
    "--offline/--online", default=None, help="Vendor everything (default: build.offline)."
)
@click.option("--upgrade", is_flag=True, help="Resolve again to the newest versions.")
@click.option("--locked", is_flag=True, help="Fail if the lock is missing or out of date.")
@click.option("--clean/--no-clean", default=None, help="Default: build.clean.")
def bind_cmd(
    path: str, offline: bool | None, upgrade: bool, locked: bool, clean: bool | None
) -> None:
    """Build the site."""
    bind(path, offline=offline, upgrade=upgrade, locked=locked, clean=clean)


@cli.command("reading-room")
@click.argument("path", default=".")
@click.option("--port", type=click.IntRange(1, 65535), default=None, help="Default: a free one.")
@click.option("--watch", is_flag=True, help="Rebuild and reload as you edit.")
@click.option("--no-open", is_flag=True, help="Do not open a browser.")
def reading_room_cmd(path: str, port: int | None, watch: bool, no_open: bool) -> None:
    """Preview the site on this computer until Ctrl+C."""
    reading_room(path, port=port, watch=watch, block=True, open_browser=not no_open)


@cli.command("circulate-via-github")
@click.argument("path", default=".")
@click.option("--overwrite", is_flag=True, help="Replace an existing workflow.")
def circulate_via_github_cmd(path: str, overwrite: bool) -> None:
    """Write a GitHub Actions workflow that publishes the site to GitHub Pages."""
    circulate_via_github(path, overwrite=overwrite)


@cli.command("circulate-via-netlify")
@click.argument("path", default=".")
@click.option("--overwrite", is_flag=True, help="Replace existing files.")
def circulate_via_netlify_cmd(path: str, overwrite: bool) -> None:
    """Write netlify.toml and a workflow that deploys the site to Netlify."""
    circulate_via_netlify(path, overwrite=overwrite)


@cli.command("collection-mirror")
@click.argument("dest")
@click.option("--package", "-p", "packages", multiple=True, help="A requirement to include.")
@click.option(
    "--mode", type=click.Choice(["packages", "full"]), default="packages", show_default=True
)
@click.option(
    "--share-links", type=click.Choice(["open", "fixed", "off"]), default="off", show_default=True
)
@click.option("--pyodide-version", default=None, help="Default: the newest tested version.")
def collection_mirror_cmd(
    dest: str, packages: tuple[str, ...], mode: str, share_links: str, pyodide_version: str | None
) -> None:
    """Write a self-contained Pyodide REPL with a package index to DEST."""
    collection_mirror(
        dest,
        packages=list(packages),
        mode=cast(MirrorMode, mode),
        share_links=cast(ShareLinks, share_links),
        pyodide_version=pyodide_version,
    )


@cli.command("check-inventory")
@click.argument("packages", nargs=-1)
@_path_option
def check_inventory_cmd(packages: tuple[str, ...], path: str) -> None:
    """Check where Pyodide would get each package (default: the collection's)."""
    rows = check_inventory(list(packages) or None, path=path)
    if any(row.status == "unavailable" for row in rows):
        raise click.exceptions.Exit(1)


@cli.command("diagnose-collection")
@click.argument("path", default=".")
def diagnose_collection_cmd(path: str) -> None:
    """Check the collection and report every problem."""
    if not diagnose_collection(path).ok:
        raise click.exceptions.Exit(1)


@cli.command("clean-shelves")
@click.argument("path", default=".")
def clean_shelves_cmd(path: str) -> None:
    """Remove the built site and leftovers from interrupted builds."""
    clean_shelves(path)


@cli.command("collection-example")
@click.argument("name")
@click.argument("dest", required=False)
def collection_example_cmd(name: str, dest: str | None) -> None:
    """Copy an included example to DEST (default: a new temporary directory)."""
    click.echo(str(collection_example(name, dest)))


@cli.command("pyodide-cache-info")
def pyodide_cache_info_cmd() -> None:
    """Show what the download cache holds."""
    pyodide_cache_info()


@cli.command("pyodide-cache-clear")
@click.argument("versions", nargs=-1)
@click.option("--yes", "-y", is_flag=True, help="Do not ask before clearing everything.")
def pyodide_cache_clear_cmd(versions: tuple[str, ...], yes: bool) -> None:
    """Delete cached runtimes (VERSIONS), or everything."""
    if not versions and not yes:
        click.confirm("Delete every cached Pyodide runtime, wheel and index page?", abort=True)
    pyodide_cache_clear(list(versions) or None)


def main(argv: Sequence[str] | None = None) -> None:
    """The console entry point."""
    cli.main(
        args=list(argv) if argv is not None else None,
        prog_name="pyodidarian",
        windows_expand_args=False,
    )
