import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

from pyodidarian import __version__, deploy
from pyodidarian.bind import bind
from pyodidarian.errors import FilesError
from tests.sitekit import collection


def git_repo(path: Path, branch: str = "main", origin_head: str | None = None) -> Path:
    """A repository checked out on ``branch``; ``origin_head`` is origin's default branch as
    ``git clone`` records it (``refs/remotes/origin/HEAD``)."""
    (path / ".git").mkdir(parents=True)
    (path / ".git" / "HEAD").write_text(f"ref: refs/heads/{branch}\n", encoding="utf-8")
    if origin_head is not None:
        remotes = path / ".git" / "refs" / "remotes" / "origin"
        remotes.mkdir(parents=True)
        (remotes / "HEAD").write_text(f"ref: refs/remotes/origin/{origin_head}\n", encoding="utf-8")
    return path


def published_branches(workflow: Path) -> list[str]:
    return yaml.safe_load(workflow.read_text(encoding="utf-8"))[True]["push"]["branches"]


def steps(job: dict) -> list[dict]:
    return job["steps"]


def run_lines(job: dict) -> list[str]:
    return [s["run"] for s in job["steps"] if "run" in s]


def test_github_workflow_builds_locked_and_deploys_on_push_only(tmp_path: Path) -> None:
    repo = git_repo(tmp_path / "repo")
    collection(repo, "project:\n  name: c\n")
    (written,) = deploy.circulate_via_github(repo)
    assert written == repo / ".github/workflows/pyodidarian.yml"
    wf = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert wf[True]["push"]["branches"] == ["main"]  # PyYAML reads the `on:` key as True
    assert "pull_request" in wf[True]
    assert wf["permissions"] == {"contents": "read"}
    build, deploy_job = wf["jobs"]["build"], wf["jobs"]["deploy"]
    assert f'python -m pip install "pyodidarian=={__version__}"' in run_lines(build)
    bind_step = next(s for s in steps(build) if s.get("run") == "pyodidarian bind --locked")
    assert bind_step["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
    assert bind_step["env"]["PYODIDARIAN_CACHE_DIR"] == "${{ runner.temp }}/pyodidarian-cache"
    cache = next(s for s in steps(build) if s.get("uses", "").startswith("actions/cache@"))
    assert cache["with"]["path"] == "${{ runner.temp }}/pyodidarian-cache"
    upload = next(s for s in steps(build) if "upload-pages-artifact" in s.get("uses", ""))
    assert upload["with"]["path"] == "_site"
    assert "permissions" not in build
    assert deploy_job["permissions"] == {"pages": "write", "id-token": "write"}
    assert deploy_job["if"] == "github.event_name != 'pull_request'"
    for job in wf["jobs"].values():
        assert 0 < job["timeout-minutes"] <= 30
    # A pull request builds in a group of its own: in the deploy's group it would cancel a
    # push's pending deploy (GitHub keeps only the newest pending run of a group).
    assert wf["concurrency"] == {
        "group": "${{ github.event_name == 'pull_request' && "
        "format('{0}-{1}', github.workflow, github.ref) || 'pages' }}",
        "cancel-in-progress": False,
    }


def test_a_collection_in_a_subdirectory(tmp_path: Path, capsys) -> None:
    repo = git_repo(tmp_path / "repo", branch="trunk")
    collection(repo / "sites" / "course", "project:\n  name: c\nbuild:\n  output-dir: public\n")
    (written,) = deploy.circulate_via_github(repo / "sites" / "course")
    assert written.parent == repo / ".github/workflows"
    wf = yaml.safe_load(written.read_text(encoding="utf-8"))
    build = wf["jobs"]["build"]
    assert wf[True]["push"]["branches"] == ["trunk"]
    assert build["defaults"]["run"]["working-directory"] == "sites/course"
    upload = next(s for s in build["steps"] if "upload-pages-artifact" in s.get("uses", ""))
    assert upload["with"]["path"] == "sites/course/public"
    cache = next(s for s in build["steps"] if s.get("uses", "").startswith("actions/cache@"))
    assert "sites/course/pylock.pyodidarian.toml" in cache["with"]["key"]
    err = capsys.readouterr().err
    assert "Source to GitHub Actions" in err and "cannot set response headers" in err


def test_a_workflow_written_on_a_feature_branch_publishes_the_default_branch(
    tmp_path: Path, capsys
) -> None:
    # A protected main means writing the workflow on a branch and merging it: the workflow
    # must publish pushes to origin's default branch, not to the branch it was written on.
    repo = git_repo(tmp_path / "repo", branch="feature-x", origin_head="trunk")
    collection(repo, "project:\n  name: c\n")
    (github,) = deploy.circulate_via_github(repo)
    (_, netlify) = deploy.circulate_via_netlify(repo)
    assert published_branches(github) == ["trunk"]
    assert published_branches(netlify) == ["trunk"]
    err = capsys.readouterr().err
    assert "every push to trunk (origin's default branch)" in err
    assert "feature-x" not in err


def git(cwd: Path, *args: str) -> None:
    config = cwd.parent / "gitconfig"  # no user or system settings (signing, hooks, names)
    config.touch()
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": str(config),
        "GIT_CONFIG_NOSYSTEM": "1",
        # Loose ref files, the layout default_branch reads, even where git defaults to
        # reftable (a reftable repository gets the warned fall-back instead).
        "GIT_DEFAULT_REF_FORMAT": "files",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.org",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.org",
    }
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_a_worktree_reads_the_default_branch_through_its_git_file(tmp_path: Path) -> None:
    # A worktree's .git is a file ("gitdir: ..."): its HEAD is its own, and origin's refs are
    # in the main repository's git directory ("commondir").
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-b", "trunk")
    git(main, "commit", "--allow-empty", "-m", "start")
    git(main, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    git(main, "worktree", "add", "-b", "feature-x", str(tmp_path / "wt"))
    worktree = tmp_path / "wt"
    assert (worktree / ".git").is_file()
    collection(worktree, "project:\n  name: c\n")
    (written,) = deploy.circulate_via_github(worktree)
    assert written == worktree / ".github/workflows/pyodidarian.yml"
    assert published_branches(written) == ["trunk"]


def test_a_submodule_reads_the_default_branch_through_a_relative_git_file(
    tmp_path: Path,
) -> None:
    parent = git_repo(tmp_path / "parent")
    modules = parent / ".git" / "modules" / "site"
    (modules / "refs" / "remotes" / "origin").mkdir(parents=True)
    (modules / "HEAD").write_text("ref: refs/heads/feature-x\n", encoding="utf-8")
    (modules / "refs" / "remotes" / "origin" / "HEAD").write_text(
        "ref: refs/remotes/origin/trunk\n", encoding="utf-8"
    )
    sub = collection(parent / "site", "project:\n  name: c\n")
    (sub / ".git").write_text("gitdir: ../.git/modules/site\n", encoding="utf-8")
    (written,) = deploy.circulate_via_github(sub)
    assert published_branches(written) == ["trunk"]


@pytest.mark.parametrize(
    ("head", "branch"),
    [("ref: refs/heads/feature-x\n", "feature-x"), ("0123456789abcdef\n", "main")],
    ids=["checked-out", "detached"],
)
def test_without_origins_default_branch_it_warns_which_branch_publishes(
    tmp_path: Path, capsys, head: str, branch: str
) -> None:
    # A repository created here and pushed has no refs/remotes/origin/HEAD: the checked-out
    # branch (or main) is a guess, and the user is told how to correct it.
    repo = git_repo(tmp_path / "repo")
    (repo / ".git" / "HEAD").write_text(head, encoding="utf-8")
    collection(repo, "project:\n  name: c\n")
    (written,) = deploy.circulate_via_github(repo)
    assert published_branches(written) == [branch]
    err = " ".join(capsys.readouterr().err.split())
    assert f"pushes to {branch} (" in err
    assert "git remote set-head origin --auto" in err and "--overwrite" in err


def test_outside_a_git_repository_it_says_where_to_move_it(tmp_path: Path, capsys) -> None:
    root = collection(tmp_path / "c", "project:\n  name: c\n")
    (written,) = deploy.circulate_via_github(root)
    assert written == root / ".github/workflows/pyodidarian.yml"
    assert "is not in a git repository" in capsys.readouterr().err


def test_existing_files_are_not_overwritten_unless_asked(tmp_path: Path) -> None:
    repo = git_repo(tmp_path / "repo")
    collection(repo, "project:\n  name: c\n")
    wf = repo / ".github/workflows/pyodidarian.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text("mine\n", encoding="utf-8")
    with pytest.raises(FilesError, match="already exists; nothing was written"):
        deploy.circulate_via_github(repo)
    assert wf.read_text(encoding="utf-8") == "mine\n"
    deploy.circulate_via_github(repo, overwrite=True)
    assert wf.read_text(encoding="utf-8").startswith("# Generated by pyodidarian")


def test_netlify_writes_the_publish_folder_and_a_deploy_workflow(tmp_path: Path) -> None:
    repo = git_repo(tmp_path / "repo")
    collection(repo, "project:\n  name: c\n")
    written = deploy.circulate_via_netlify(repo)
    assert written == [repo / "netlify.toml", repo / ".github/workflows/pyodidarian-netlify.yml"]
    # [build] publish only: _headers is the only source of COOP/COEP and cache rules.
    toml = tomllib.loads((repo / "netlify.toml").read_text(encoding="utf-8"))
    assert toml == {"build": {"publish": "_site"}}
    wf = yaml.safe_load(written[1].read_text(encoding="utf-8"))
    job = wf["jobs"]["deploy"]
    step = next(s for s in job["steps"] if s.get("name") == "Deploy to Netlify")
    assert step["run"] == f"npx --yes {deploy.NETLIFY_CLI} deploy --prod --dir=_site --no-build"
    assert step["if"] == "github.event_name != 'pull_request'"
    assert step["env"] == {
        "NETLIFY_AUTH_TOKEN": "${{ secrets.NETLIFY_AUTH_TOKEN }}",
        "NETLIFY_SITE_ID": "${{ secrets.NETLIFY_SITE_ID }}",
    }
    assert "pyodidarian bind --locked" in run_lines(job)
    assert wf["concurrency"] == {  # a pull request never joins the deploy's group
        "group": "${{ github.event_name == 'pull_request' && "
        "format('{0}-{1}', github.workflow, github.ref) || 'netlify' }}",
        "cancel-in-progress": False,
    }


def test_the_site_directory_alone_carries_isolation(tmp_path: Path, cached_lock) -> None:
    # A drag-and-drop of _site/ onto Netlify uploads no netlify.toml: the site's own _headers
    # must carry COOP/COEP (webrarian's M23 bug was a site that lost them to netlify.toml).
    repo = git_repo(tmp_path / "repo")
    collection(repo, "project:\n  name: c\n")
    deploy.circulate_via_netlify(repo)
    bind(repo)
    assert "Cross-Origin" not in (repo / "netlify.toml").read_text(encoding="utf-8")
    assert (
        "/*\n  Cross-Origin-Opener-Policy: same-origin\n"
        "  Cross-Origin-Embedder-Policy: require-corp"
    ) in (repo / "_site/_headers").read_text(encoding="utf-8")


def cache_paths_in_toml(repo: Path) -> set[str]:
    toml = tomllib.loads((repo / "netlify.toml").read_text(encoding="utf-8"))
    return {
        h["for"]
        for h in toml.get("headers", [])
        if any(k.lower() == "cache-control" for k in h["values"])
    }


def cache_paths_in_headers(repo: Path) -> set[str]:
    found: set[str] = set()
    current = ""
    for line in (repo / "_site/_headers").read_text(encoding="utf-8").splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            current = line.strip()
        elif line.strip().lower().startswith("cache-control:"):
            found.add(current)
    return found


def test_netlify_toml_and_headers_never_set_the_same_path(tmp_path: Path, mini_runtime) -> None:
    # Netlify joins a header both files set for a path: `no-cache, no-cache` on the page,
    # `immutable, ..., immutable` on the wheels. Checked offline too, for the engine rules,
    # and after a rule is added to netlify.toml by hand.
    repo = git_repo(tmp_path / "repo")
    collection(repo, "project:\n  name: c\n", {"a.py": ""})
    deploy.circulate_via_netlify(repo)
    assert cache_paths_in_toml(repo) == set()  # the generated file sets no header
    for offline in (False, True):
        bind(repo, offline=offline)
        in_headers = cache_paths_in_headers(repo)
        assert {"/index.html", "/wheels/*"} <= in_headers, "a cache rule was dropped"
    with (repo / "netlify.toml").open("a", encoding="utf-8") as fh:
        fh.write('\n[[headers]]\nfor = "/wheels/*"\n')
        fh.write('[headers.values]\nCache-Control = "no-store"\n')
    for offline in (False, True):
        bind(repo, offline=offline)
        in_toml, in_headers = cache_paths_in_toml(repo), cache_paths_in_headers(repo)
        assert in_toml == {"/wheels/*"} and "/index.html" in in_headers
        assert in_headers.isdisjoint(in_toml), in_headers & in_toml


def test_awkward_names_survive_yaml_hashfiles_and_the_shell(tmp_path: Path) -> None:
    # "#" after a space starts a YAML comment, "'" ends a hashFiles string, "[" is a glob.
    repo = git_repo(tmp_path / "repo", branch="it's-#1")
    root = collection(
        repo / "a #1 [draft]", "project:\n  name: c\nbuild:\n  output-dir: 'public #1'\n"
    )
    (written,) = deploy.circulate_via_github(root)
    wf = yaml.safe_load(written.read_text(encoding="utf-8"))
    build = wf["jobs"]["build"]
    assert wf[True]["push"]["branches"] == ["it's-#1"]
    assert build["defaults"]["run"]["working-directory"] == "a #1 [draft]"
    upload = next(s for s in build["steps"] if "upload-pages-artifact" in s.get("uses", ""))
    assert upload["with"]["path"] == "a #1 [draft]/public #1"
    cache = next(s for s in build["steps"] if s.get("uses", "").startswith("actions/cache@"))
    assert cache["with"]["key"] == (
        "pyodidarian-${{ hashFiles('a #1 [[]draft]/pylock.pyodidarian.toml') }}"
    )
    (_, netlify) = deploy.circulate_via_netlify(root)
    job = yaml.safe_load(netlify.read_text(encoding="utf-8"))["jobs"]["deploy"]
    step = next(s for s in job["steps"] if s.get("name") == "Deploy to Netlify")
    assert step["run"] == (
        f"npx --yes {deploy.NETLIFY_CLI} deploy --prod --dir='public #1' --no-build"
    )


def test_glob_literal() -> None:
    assert deploy.glob_literal("a*b?/[x]/pylock.toml") == "a[*]b[?]/[[]x]/pylock.toml"
    assert deploy.glob_literal("#c/pylock.toml") == "./#c/pylock.toml"
    assert deploy.glob_literal("!c/pylock.toml") == "./!c/pylock.toml"
    # "\" is the pattern's own escape character, so a literal one must be doubled first.
    assert deploy.glob_literal("a\\b/pylock.toml") == "a\\\\b/pylock.toml"


def test_an_output_dir_outside_the_collection_is_refused(tmp_path: Path) -> None:
    repo = git_repo(tmp_path / "repo")
    root = collection(repo / "c", "project:\n  name: c\nbuild:\n  output-dir: ../elsewhere\n")
    with pytest.raises(FilesError, match="outside the collection"):
        deploy.circulate_via_github(root)
    assert not (repo / ".github").exists()


def test_netlify_refuses_before_writing_anything(tmp_path: Path) -> None:
    repo = git_repo(tmp_path / "repo")
    collection(repo, "project:\n  name: c\n")
    (repo / "netlify.toml").write_text("mine\n", encoding="utf-8")
    with pytest.raises(FilesError, match="netlify.toml already exists"):
        deploy.circulate_via_netlify(repo)
    assert not (repo / ".github").exists()


def test_templates_leave_no_placeholders() -> None:
    values = dict.fromkeys(["VERSION", "BRANCH", "WORKDIR", "CACHE_KEY", "SITE", "DEPLOY"], "x")
    for name in ("github-pages.yml", "netlify.yml"):
        assert not deploy._PLACEHOLDER.search(deploy.render(name, values))
    with pytest.raises(ValueError, match="unfilled placeholders"):
        deploy.render("github-pages.yml", {})
