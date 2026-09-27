"""Deployment: a GitHub Actions workflow for GitHub Pages, or one for Netlify.

Both workflows install the pyodidarian version that wrote them and run
``pyodidarian bind --locked``, so CI builds exactly the packages in the committed lock. The
deploying step runs only on pushes, never on pull requests, and only the Pages deploy job gets
write permissions.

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


def default_branch(repo: Path) -> str:
    """The checked-out branch (from ``.git/HEAD``), else ``main``."""
    head = repo / ".git" / "HEAD"
    try:
        text = head.read_text(encoding="utf-8").strip()
    except OSError:
        return "main"
    prefix = "ref: refs/heads/"
    return text[len(prefix) :] if text.startswith(prefix) else "main"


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


def _context(path: PathLike) -> tuple[Config, Path, str, dict[str, str]]:
    """The collection's config, the repository root, the output folder relative to the
    collection, and the template values (already quoted for YAML)."""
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
    values = {
        "VERSION": __version__,
        "BRANCH": yaml_string(default_branch(repo)),
        "WORKDIR": yaml_string(workdir),
        "CACHE_KEY": yaml_string(f"pyodidarian-${{{{ hashFiles('{pattern}') }}}}"),
        "SITE": yaml_string(site),
        "DEPLOY": yaml_string(
            f"npx --yes {NETLIFY_CLI} deploy --prod --dir={shlex.quote(output_dir)} --no-build"
        ),
    }
    return config, repo, output_dir, values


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
    site and publish it to GitHub Pages; return the paths written."""
    _, repo, _, values = _context(path)
    written = _write(
        {repo / WORKFLOW_DIR / GITHUB_WORKFLOW: render("github-pages.yml", values)},
        overwrite=overwrite,
    )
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
    builds the site and deploys it with the Netlify CLI; return the paths written.

    The site's own ``_headers`` carries cross-origin isolation and caching, so a CLI deploy
    and a drag-and-drop of the folder get the same headers."""
    config, repo, output_dir, values = _context(path)
    toml = headers.render_netlify_toml(publish=output_dir)
    written = _write(
        {
            config.root / NETLIFY_TOML: toml,
            repo / WORKFLOW_DIR / NETLIFY_WORKFLOW: render("netlify.yml", values),
        },
        overwrite=overwrite,
    )
    _ui.info(
        "Next: add the repository secrets NETLIFY_AUTH_TOKEN and NETLIFY_SITE_ID, then commit "
        "the workflow, netlify.toml and pylock.pyodidarian.toml"
    )
    _ui.info(
        f"Without CI: run `pyodidarian bind` and drag the {output_dir} folder onto "
        "https://app.netlify.com/drop; its _headers file keeps cross-origin isolation there too"
    )
    return written
