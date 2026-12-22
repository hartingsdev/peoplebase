"""The rules for releases, in real Git repositories. Every test has one of its own."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from peoplebase.schema import STEPS

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "release.py"
SCHEMA = "src/peoplebase/schema.py"
NOTES = "src/peoplebase/whats_new.py"
# Every version the tests release has its notes, unless a test says otherwise.
NOTED = [*(f"1.0.{patch}" for patch in range(12)), "1.1.0"]

# Nothing of the settings on this machine, signing in particular, and no repository from outside.
ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")} | {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.org",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.org",
}


class Repository:
    def __init__(self, folder: Path, object_format: str):
        self.folder = folder
        self.git("init", "-q", "-b", "main", f"--object-format={object_format}")
        self.write_notes(NOTED)
        self.commit("feat: Begin", steps=1)
        self.commit("feat: Second step", steps=2)

    def git(self, *args: str) -> str:
        command = ["git", *args]
        done = subprocess.run(
            command, cwd=self.folder, env=ENV, check=True, stdout=subprocess.PIPE, encoding="utf-8"
        )
        return done.stdout.strip()

    def commit(self, subject: str, steps: int | None = None, schema: str = "") -> None:
        """Changes the app, or with `steps` or `schema` the database."""
        if steps:
            names = [f"_step_{number}" for number in range(1, steps + 1)]
            functions = "\n".join(f"def {name}(db): ..." for name in names)
            schema = f"from .missing import nothing\n{functions}\nSTEPS = ({', '.join(names)},)\n"
        file = self.folder / (SCHEMA if schema else "app.txt")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(schema or subject, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)
        if self.git("branch", "--show-current") == "main":  # what a checkout on GitHub brings along
            self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def write_notes(self, versions: list[str]) -> None:
        entries = "".join(f'    ("{version}", (q("Something"),)),\n' for version in versions)
        file = self.folder / NOTES
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"from .missing import q\nNOTES = (\n{entries})\n", encoding="utf-8")

    def branch(self, name: str, start: str = "HEAD") -> None:
        self.git("switch", "-q", "-c", name, start)

    def released(self, version: str) -> None:
        """Sets the tag like the workflow does after a successful release."""
        self.git("tag", version)

    def run(self, *args: str, folder: str = ".") -> tuple[int, str, str]:
        command = [sys.executable, SCRIPT, *args]
        done = subprocess.run(
            command, check=False, cwd=self.folder / folder, env=ENV, capture_output=True, encoding="utf-8"
        )
        return done.returncode, done.stdout.strip(), done.stderr.strip()

    def version(self, branch: str) -> str:
        status, output, problem = self.run("version", branch)
        assert (status, problem) == (0, "")
        return output

    def notes(self, version: str) -> str:
        status, output, problem = self.run("notes", version)
        assert (status, problem) == (0, "")
        return output

    def refusal(self, *args: str, folder: str = ".") -> str:
        """The reason, without a version and without a traceback."""
        status, output, problem = self.run(*args, folder=folder)
        assert (status, output) == (1, "") and "Traceback" not in problem
        return problem


# This repository uses SHA-256, most others SHA-1.
@pytest.fixture(params=["sha256", "sha1"])
def repo(tmp_path, request):
    return Repository(tmp_path, request.param)


def test_starts_at_0_and_counts_up_with_every_release(repo):
    repo.branch("release/1.0")
    assert repo.version("release/1.0") == "1.0.0"
    repo.released("1.0.0")
    repo.commit("fix: One")
    assert repo.version("release/1.0") == "1.0.1"
    repo.released("1.0.1")
    repo.commit("fix: Two")
    repo.commit("fix: Three")
    assert repo.version("release/1.0") == "1.0.2"


def test_counts_as_numbers_not_as_text(repo):
    repo.branch("release/1.0")
    repo.released("1.0.0")
    for patch in range(1, 11):
        repo.commit(f"fix: Number {patch}")
        repo.released(f"1.0.{patch}")
    repo.commit("fix: Next")
    assert repo.version("release/1.0") == "1.0.11"


def test_a_commit_keeps_its_version(repo):
    repo.branch("release/1.0")
    repo.released("1.0.0")
    assert repo.version("release/1.0") == "1.0.0"


def test_a_tag_with_a_message_counts_too(repo):
    repo.branch("release/1.0")
    repo.git("tag", "-a", "-m", "First", "1.0.0")
    assert repo.version("release/1.0") == "1.0.0"
    repo.commit("fix: One")
    assert repo.version("release/1.0") == "1.0.1"


def test_the_number_of_a_failed_release_goes_to_the_next_attempt(repo):
    repo.branch("release/1.0")
    repo.released("1.0.0")
    repo.commit("fix: Broken")
    assert repo.version("release/1.0") == "1.0.1"
    repo.commit("fix: Repaired")
    assert repo.version("release/1.0") == "1.0.1"


def test_other_lines_and_other_tags_do_not_count(repo):
    repo.released("1.0.0")
    repo.git("tag", "v9.9.9")
    repo.git("tag", "1.1.0-test")
    repo.commit("feat: More")
    repo.branch("release/1.1")
    assert repo.version("release/1.1") == "1.1.0"
    repo.released("1.1.0")
    repo.branch("release/1.0", "1.0.0")
    repo.commit("fix: Old line")
    assert repo.version("release/1.0") == "1.0.1"


def test_a_branch_called_like_a_version_is_not_mistaken_for_it(repo):
    repo.branch("release/1.0")
    repo.released("1.0.0")
    repo.commit("fix: One")
    repo.git("branch", "1.0.0")
    assert repo.version("release/1.0") == "1.0.1"


@pytest.mark.parametrize(
    "branch",
    ["main", "release/1", "release/1.0.0", "release/01.0", "release/1.x", "release/v1.0", "x/release/1.0"]
    + ["release/1.0\n", "release/١.0", ""],
)
def test_refuses_other_branch_names(repo, branch):
    assert "no release branch" in repo.refusal("version", branch)


def test_refuses_a_first_version_that_is_not_on_main(repo):
    repo.branch("release/1.0")
    repo.commit("fix: Only here")
    assert "has to be a commit of main" in repo.refusal("version", "release/1.0")


def test_the_first_version_may_be_an_older_commit_of_main(repo):
    repo.branch("release/1.0")
    repo.git("switch", "-q", "main")
    repo.commit("feat: Later")
    repo.git("switch", "-q", "release/1.0")
    assert repo.version("release/1.0") == "1.0.0"


def test_refuses_a_patch_that_changes_the_database(repo):
    repo.branch("release/1.0")
    repo.released("1.0.0")
    repo.commit("fix: With a step", steps=3)
    assert "must not change the database" in repo.refusal("version", "release/1.0")
    repo.commit("fix: Something after it")
    assert "must not change the database" in repo.refusal("version", "release/1.0")
    repo.git("reset", "-q", "--hard", "1.0.0")
    repo.commit("fix: Same number of steps", schema="STEPS = (_other, _step_2)\n")
    assert "must not change the database" in repo.refusal("version", "release/1.0")


def test_notices_a_changed_database_from_every_folder(repo):
    repo.branch("release/1.0")
    repo.released("1.0.0")
    repo.commit("fix: With a step", steps=3)
    assert "must not change the database" in repo.refusal("version", "release/1.0", folder="src")


def test_refuses_a_branch_whose_history_has_been_rewritten(repo):
    repo.branch("release/1.0")
    repo.released("1.0.0")
    repo.commit("fix: One")
    repo.released("1.0.1")
    repo.git("reset", "-q", "--hard", "1.0.0")
    repo.commit("fix: Something else")
    assert "does not contain 1.0.1" in repo.refusal("version", "release/1.0")


def test_refuses_a_version_without_notes_for_the_users(repo):
    repo.write_notes(["1.0.0"])
    repo.commit("docs: Only the first notes")
    repo.branch("release/1.0")
    assert repo.version("release/1.0") == "1.0.0"
    repo.released("1.0.0")
    repo.commit("fix: One")
    assert "no notes for 1.0.1" in repo.refusal("version", "release/1.0")
    repo.write_notes(["1.0.1", "1.0.0"])
    repo.commit("docs: Notes for 1.0.1")
    assert repo.version("release/1.0") == "1.0.1"


@pytest.mark.parametrize("content", [None, "NOTES = collect()\n"])
def test_refuses_notes_it_cannot_read(repo, content):
    if content is None:
        (repo.folder / NOTES).unlink()
    else:
        (repo.folder / NOTES).write_text(content, encoding="utf-8")
    repo.commit("feat: Other notes")
    repo.branch("release/1.0")
    assert "whats_new.py" in repo.refusal("version", "release/1.0")


def test_notes_name_changes_and_database_since_the_version_before(repo):
    repo.released("1.0.0")
    repo.commit("feat: Third step", steps=3)
    repo.commit("fix: “Quotes” & $(signs) stay text")
    notes = repo.notes("1.1.0")
    assert "- fix: “Quotes” & $(signs) stay text\n- feat: Third step" in notes
    assert "Second step" not in notes
    assert "Version 2 becomes 3. Going back needs a backup" in notes
    assert "## For the rollout" in notes


def test_notes_compare_a_patch_with_its_own_line(repo):
    repo.released("1.0.0")
    repo.commit("feat: Third step", steps=3)
    repo.released("1.1.0")
    repo.branch("release/1.0", "1.0.0")
    repo.commit("fix: Old line")
    notes = repo.notes("1.0.1")
    assert "- fix: Old line" in notes and "Third step" not in notes
    assert "Unchanged, version 2." in notes


def test_notes_are_the_same_once_the_tag_is_set(repo):
    repo.released("1.0.0")
    repo.commit("fix: One")
    before = repo.notes("1.0.1")
    repo.released("1.0.1")
    assert repo.notes("1.0.1") == before


def test_notes_of_the_first_version_and_of_one_without_changes(repo):
    notes = repo.notes("1.0.0")
    assert "First version." in notes and "Version 2." in notes
    repo.released("1.0.0")
    assert "Rebuilt without changes to the app." in repo.notes("1.0.1")


def test_notes_refuse_a_database_without_readable_steps(repo):
    repo.commit("feat: Other way", schema="STEPS = collect()\n")
    assert "STEPS" in repo.refusal("notes", "1.0.0")


@pytest.mark.parametrize(
    "args", [("notes", "1.0"), ("notes", "v1.0.0"), ("notes", ""), ("other", "1.0.0"), ()]
)
def test_refuses_anything_else(repo, args):
    assert repo.refusal(*args)


def test_the_steps_of_this_app_are_counted_correctly():
    spec = importlib.util.spec_from_file_location("release", SCRIPT)
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    assert release.steps((ROOT / SCHEMA).read_text(encoding="utf-8")) == len(STEPS)
