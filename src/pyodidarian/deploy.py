"""Deployment: a GitHub Actions workflow for GitHub Pages, or one for Netlify.

Both workflows install the pyodidarian version that wrote them and run
``pyodidarian bind --locked``, so CI builds exactly the packages in the committed lock. The
deploying step runs only on pushes to the repository's default branch (:func:`default_branch`),
never on pull requests, and only the Pages deploy job gets write permissions.

Every value spliced into a workflow is a double-quoted YAML scalar (JSON's string syntax),
so a folder or branch named ``a #1`` or ``it's`` cannot end the value early or start a
comment; a path also passes through ``hashFiles`` (an ``@actions/glob`` pattern) and the
shell, and is escaped for each.
"""

from __future__ import annotations

import json
import re
import shlex
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import Literal, NamedTuple

from pyodidarian import _output, _ui, headers
from pyodidarian._version import __version__
from pyodidarian.collection import PathLike, require_root
from pyodidarian.config import LOCK_NAME, Config, emit_warnings, load_config
from pyodidarian.errors import FilesError

WORKFLOW_DIR = ".github/workflows"
GITHUB_WORKFLOW = "pyodidarian.yml"
NETLIFY_WORKFLOW = "pyodidarian-netlify.yml"
NETLIFY_TOML = "netlify.toml"
NETLIFY_CLI = "netlify-cli@27.8.1"
_TEMPLATES = resources.files("pyodidarian") / "_templates" / "deploy"
_PLACEHOLDER = re.compile(r"@[A-Z_]+@")


class Branch(NamedTuple):
    """The branch a workflow publishes from, and how it was found: ``origin``'s default
    branch, the ``checkout``, or a ``guess`` of ``main``."""

    name: str
    source: Literal["origin", "checkout", "guess"]


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _git_dir(repo: Path) -> Path | None:
    """``repo``'s git directory: ``.git`` itself, or the directory a ``.git`` file names
    (``gitdir: ...``, relative to ``repo`` or absolute), as in a worktree or a submodule."""
    dot_git = repo / ".git"
    if dot_git.is_dir():
        return dot_git
    text = _read(dot_git)
    if text is None or not text.startswith("gitdir:"):
        return None
    return repo / text.removeprefix("gitdir:").strip()


def _symref(path: Path, prefix: str) -> str | None:
    """The branch the symbolic ref in ``path`` names under ``prefix``, else None."""
    text = _read(path)
    if text is None or not text.startswith(f"ref: {prefix}"):
        return None
    name = text.removeprefix(f"ref: {prefix}")
    # A reftable repository keeps its refs elsewhere; its HEAD file names this placeholder.
    return name if name and name != ".invalid" else None


def default_branch(repo: Path) -> Branch:
    """The branch the workflows publish from.

    ``origin``'s default branch (``refs/remotes/origin/HEAD``, which ``git clone`` records)
    comes first: a workflow written on a feature branch, as a protected ``main`` requires,
    must still publish pushes to the default branch once it is merged. Without it, the
    checked-out branch, else ``main``. A worktree's own git directory holds its ``HEAD``, and
    ``commondir`` points to the shared one that holds origin's refs."""
    git_dir = _git_dir(repo)
    if git_dir is None:
        return Branch("main", "guess")
    common = _read(git_dir / "commondir")
    shared = git_dir / common if common else git_dir
    origin = _symref(shared / "refs" / "remotes" / "origin" / "HEAD", "refs/remotes/origin/")
    if origin:
        return Branch(origin, "origin")
    checkout = _symref(git_dir / "HEAD", "refs/heads/")
    return Branch(checkout, "checkout") if checkout else Branch("main", "guess")


def _say_branch(branch: Branch, workflow: Path) -> None:
    """Name the branch whose pushes publish, and how to correct a guess."""
    if branch.source == "origin":
        _ui.info(
            f"The workflow publishes the site on every push to {branch.name} (origin's "
            "default branch)"
        )
        return
    why = "the branch checked out here" if branch.source == "checkout" else "a guess"
    _ui.warning(
        f"The workflow publishes the site on pushes to {branch.name} ({why}): origin's default "
        "branch is not recorded here. If the repository's default branch is another one, run "
        "`git remote set-head origin --auto` and write the workflow again with overwrite=True "
        f"(on the command line, --overwrite), or change `branches:` in {workflow}"
    )


def render(template: str, values: dict[str, str]) -> str:
    text = (_TEMPLATES / template).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace(f"@{key}@", value)
    left = _PLACEHOLDER.findall(text)
    if left:
        raise ValueError(f"unfilled placeholders in {template}: {', '.join(sorted(set(left)))}")
    return text


def yaml_string(value: str) -> str:
    """``value`` as a double-quoted YAML scalar (a JSON string is one)."""
    return json.dumps(value, ensure_ascii=False)


def glob_literal(path: str) -> str:
    """``path`` as an ``@actions/glob`` pattern that matches only itself, for ``hashFiles``:
    a literal ``\\`` is escaped first (it is the pattern's own escape character), then ``*``,
    ``?`` and ``[`` are wrapped in brackets, and a leading ``#`` (a comment) or ``!`` (an
    exclusion) gets ``./`` in front."""
    escaped = re.sub(r"([*?\[])", r"[\1]", path.replace("\\", "\\\\"))
    return f"./{escaped}" if escaped.startswith(("#", "!")) else escaped


def _context(path: PathLike) -> tuple[Config, Path, str, Branch, dict[str, str]]:
    """The collection's config, the repository root, the output folder relative to the
    collection, the branch that publishes, and the template values (quoted for YAML)."""
    root = require_root(path)
    config = load_config(root)
    emit_warnings(config)
    # A workflow that uploads a folder outside the collection would publish the wrong files;
    # bind refuses such an output-dir too.
    output = _output.check_inside_root(_output.output_path(config), root)
    repo = _output.repo_root(root)
    if repo is None:
        _ui.warning(
            f"{root} is not in a git repository; the workflow is written there, so move "
            f"{WORKFLOW_DIR}/ to the repository root when you create one"
        )
        repo = root
    workdir = root.relative_to(repo).as_posix() if root != repo else "."
    lock = LOCK_NAME if workdir == "." else f"{workdir}/{LOCK_NAME}"
    site = PurePosixPath(output.relative_to(repo).as_posix()).as_posix()
    output_dir = output.relative_to(root).as_posix()
    pattern = glob_literal(lock).replace("'", "''")  # a quote doubles in an expression string
    branch = default_branch(repo)
    values = {
        "VERSION": __version__,
        "BRANCH": yaml_string(branch.name),
        "WORKDIR": yaml_string(workdir),
        "CACHE_KEY": yaml_string(f"pyodidarian-${{{{ hashFiles('{pattern}') }}}}"),
        "SITE": yaml_string(site),
        "DEPLOY": yaml_string(
            f"npx --yes {NETLIFY_CLI} deploy --prod --dir={shlex.quote(output_dir)} --no-build"
        ),
    }
    return config, repo, output_dir, branch, values


def _write(files: dict[Path, str], *, overwrite: bool) -> list[Path]:
    existing = [p for p in files if p.exists()]
    if existing and not overwrite:
        names = ", ".join(str(p) for p in existing)
        raise FilesError(
            f"{names} already exist{'s' if len(existing) == 1 else ''}; nothing was written. "
            "Pass overwrite=True (on the command line, --overwrite) to replace them"
        )
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        _ui.success(f"Wrote {path}")
    return list(files)


def circulate_via_github(path: PathLike = ".", overwrite: bool = False) -> list[Path]:
    """Write ``.github/workflows/pyodidarian.yml`` (at the git repository root) to build the
    site and publish it to GitHub Pages on every push to the repository's default branch;
    return the paths written.

    The default branch is origin's (``refs/remotes/origin/HEAD``), so the workflow can be
    written on a feature branch. A clone that does not record it gets the checked-out branch,
    and a warning that says how to correct it."""
    _, repo, _, branch, values = _context(path)
    workflow = repo / WORKFLOW_DIR / GITHUB_WORKFLOW
    written = _write({workflow: render("github-pages.yml", values)}, overwrite=overwrite)
    _say_branch(branch, workflow)
    _ui.info(
        "Next: commit the workflow and pylock.pyodidarian.toml, then set Settings > Pages > "
        "Build and deployment > Source to GitHub Actions"
    )
    _ui.info(
        "GitHub Pages cannot set response headers: the site is not cross-origin isolated there "
        "(so Ctrl+C cannot interrupt running code), and the _headers cache rules are ignored; "
        "build.service-worker: true caches the site's own files there (with build.offline: "
        "true, the Pyodide runtime too)"
    )
    return written


def circulate_via_netlify(path: PathLike = ".", overwrite: bool = False) -> list[Path]:
    """Write ``netlify.toml`` (``[build] publish`` only) and a GitHub Actions workflow that
    builds the site and deploys it with the Netlify CLI on every push to the repository's
    default branch (chosen as ``circulate_via_github`` chooses it); return the paths
    written.

    The site's own ``_headers`` carries cross-origin isolation and caching, so a CLI deploy
    and a drag-and-drop of the folder get the same headers."""
    config, repo, output_dir, branch, values = _context(path)
    toml = headers.render_netlify_toml(publish=output_dir)
    workflow = repo / WORKFLOW_DIR / NETLIFY_WORKFLOW
    written = _write(
        {config.root / NETLIFY_TOML: toml, workflow: render("netlify.yml", values)},
        overwrite=overwrite,
    )
    _say_branch(branch, workflow)
    _ui.info(
        "Next: add the repository secrets NETLIFY_AUTH_TOKEN and NETLIFY_SITE_ID, then commit "
        "the workflow, netlify.toml and pylock.pyodidarian.toml"
    )
    _ui.info(
        f"Without CI: run `pyodidarian bind` and drag the {output_dir} folder onto "
        "https://app.netlify.com/drop; its _headers file keeps cross-origin isolation there too"
    )
    return written
