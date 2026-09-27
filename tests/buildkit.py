"""Tiny PEP 517 projects with an in-tree backend and no build requirements, so wheel
builds run offline in the isolated environment."""

from __future__ import annotations

import io
import shutil
import tarfile
from pathlib import Path

BACKEND = """
import os, zipfile

NAME, VERSION, TAG = {name!r}, {version!r}, {tag!r}
REQUIRES = {requires!r}
MODULE = {module!r}
FAIL = {fail!r}
SCM = {scm!r}


def get_requires_for_build_wheel(config_settings=None):
    return []


def _version():
    # SCM: versioned from git, like setuptools-scm and hatch-vcs. Every build stands for a
    # new commit (a counter file), unless SETUPTOOLS_SCM_PRETEND_VERSION names the version.
    if not SCM:
        return VERSION
    pretend = os.environ.get("SETUPTOOLS_SCM_PRETEND_VERSION")
    if pretend:
        return pretend
    counter = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".commits")
    n = int(open(counter).read()) + 1 if os.path.exists(counter) else 1
    with open(counter, "w") as fh:
        fh.write(str(n))
    return f"{{VERSION}}.dev{{n}}"


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    if FAIL:
        import sys
        print("backend exploded: " + FAIL, file=sys.stderr)
        raise SystemExit(1)
    version = _version()
    dist = NAME.replace("-", "_")
    filename = f"{{dist}}-{{version}}-{{TAG}}.whl"
    info = f"{{dist}}-{{version}}.dist-info"
    meta = ["Metadata-Version: 2.1", f"Name: {{NAME}}", f"Version: {{version}}"]
    meta += ["Summary: built with SOURCE_DATE_EPOCH=" + os.environ.get("SOURCE_DATE_EPOCH", "")]
    meta += [f"Requires-Dist: {{r}}" for r in REQUIRES]
    meta += ["Provides-Extra: fast", 'Requires-Dist: ujson; extra == "fast"']
    with zipfile.ZipFile(os.path.join(wheel_directory, filename), "w") as zf:
        zf.writestr(f"{{dist}}/__init__.py", MODULE)
        zf.writestr(f"{{info}}/METADATA", "\\n".join(meta) + "\\n")
        wheel_meta = f"Wheel-Version: 1.0\\nRoot-Is-Purelib: true\\nTag: {{TAG}}\\n"
        zf.writestr(f"{{info}}/WHEEL", wheel_meta)
        zf.writestr(f"{{info}}/RECORD", "")
    return filename
"""

PYPROJECT = """[build-system]
requires = []
build-backend = "backend"
backend-path = ["."]
"""


def make_project(
    directory: Path,
    name: str = "purepkg",
    version: str = "0.3.0",
    *,
    tag: str = "py3-none-any",
    requires: tuple[str, ...] = ("tabulate>=0.9",),
    fail: str = "",
    scm: bool = False,
    module: str = "VALUE = 1\n",
) -> Path:
    """Write a project whose wheel holds ``module`` as its ``__init__.py``; calling it again
    on the same directory with another ``module`` stands for an edit of the sources."""
    directory.mkdir(parents=True, exist_ok=True)
    # A rewrite within the same second and of the same size would otherwise run the stale
    # backend bytecode, which Python validates by mtime and size only.
    shutil.rmtree(directory / "__pycache__", ignore_errors=True)
    (directory / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    backend = BACKEND.format(
        name=name,
        version=version,
        tag=tag,
        requires=list(requires),
        fail=fail,
        scm=scm,
        module=module,
    )
    (directory / "backend.py").write_text(backend, encoding="utf-8")
    return directory


def tarball_of(directory: Path, top: str) -> bytes:
    """A codeload-style .tar.gz whose single top-level directory is ``top``."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(directory, arcname=top)
    return buf.getvalue()
