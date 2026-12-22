"""The rules for releases, used by .github/workflows/release.yml.

Works in the Git repository of the current folder and changes nothing there.

    python3 scripts/release.py version release/1.0   prints the version for the current commit, or says why not
    python3 scripts/release.py notes 1.0.1           prints the draft of the release notes
"""

import ast
import re
import subprocess
import sys

SCHEMA = "src/peoplebase/schema.py"
NOTES = "src/peoplebase/whats_new.py"
NUMBER = "(0|[1-9][0-9]*)"

Version = tuple[int, int, int]


class Refused(Exception):
    """A reason to refuse the release, meant for the person who pushed."""


def git(*args: str) -> str:
    done = subprocess.run(
        ["git", *args], check=True, stdout=subprocess.PIPE, encoding="utf-8", errors="replace"
    )
    return done.stdout.strip()


def holds(*args: str) -> bool:
    """For questions Git answers with its exit code: 0 yes, 1 no, anything else is an error."""
    code = subprocess.call(["git", *args])
    if code not in (0, 1):
        raise subprocess.CalledProcessError(code, ["git", *args])
    return code == 0


def parse(text: str) -> Version | None:
    match = re.fullmatch(rf"{NUMBER}\.{NUMBER}\.{NUMBER}", text)
    return tuple(map(int, match.groups())) if match else None


def tag(version: Version) -> str:
    return "refs/tags/{}.{}.{}".format(*version)


def versions() -> list[Version]:
    """All versions so far, the newest last. Other tags do not count."""
    return sorted(version for name in git("tag", "--list").splitlines() if (version := parse(name)))


def commit_of(ref: str) -> str:
    return git("rev-parse", "--verify", f"{ref}^{{commit}}")


def version_for(branch: str) -> str:
    """The version the current commit of `branch` gets. A commit that already has one keeps it."""
    match = re.fullmatch(rf"release/{NUMBER}\.{NUMBER}", branch)
    if not match:
        raise Refused(f"“{branch}” is no release branch. It has to look like this: release/1.0")
    major, minor = map(int, match.groups())
    released = [version for version in versions() if version[:2] == (major, minor)]
    head = commit_of("HEAD")

    for version in reversed(released):
        if commit_of(tag(version)) == head:
            return f"{major}.{minor}.{version[2]}"
    if not released:
        if not holds("merge-base", "--is-ancestor", head, "origin/main"):
            raise Refused(
                f"The first version of {branch} has to be a commit of main. Bring the change to main first,"
                " then create the branch again from there."
            )
        return f"{major}.{minor}.0"
    last = released[-1]
    if not holds("merge-base", "--is-ancestor", tag(last), head):
        raise Refused(
            f"This commit does not contain {major}.{minor}.{last[2]}. A release branch only grows, its history"
            " is never rewritten."
        )
    # `:/` means from the top of the repository, no matter where this runs.
    if not holds("diff", "--quiet", tag((major, minor, 0)), head, "--", f":/{SCHEMA}"):
        raise Refused(
            f"{SCHEMA} has changed since {major}.{minor}.0. A patch must not change the database: it remembers"
            " only the number of its last step, so a later update would skip the step with the same number."
            " Solve it in other code or release the next minor version."
        )
    return f"{major}.{minor}.{last[2] + 1}"


def steps(source: str) -> int:
    """Length of STEPS in the source of schema.py, without running it."""
    for node in ast.parse(source).body:
        match node:
            case ast.Assign(targets=[ast.Name(id="STEPS")], value=ast.Tuple(elts=elements)):
                return len(elements)
    raise Refused(f"{SCHEMA} has no STEPS written as a tuple, so the version of the database is unknown.")


def noted_versions(source: str) -> set[str]:
    """The versions that NOTES in the source of whats_new.py tells the users about, without running it."""
    for node in ast.parse(source).body:
        match node:
            case ast.Assign(targets=[ast.Name(id="NOTES")], value=ast.Tuple(elts=releases)):
                return {
                    release.elts[0].value
                    for release in releases
                    if isinstance(release, ast.Tuple) and isinstance(release.elts[0], ast.Constant)
                }
    raise Refused(f"{NOTES} has no NOTES written as a tuple.")


def require_notes(version: str) -> None:
    """Refuses a version that would tell the people who use the app nothing."""
    try:
        source = git("show", f"HEAD:{NOTES}")
    except subprocess.CalledProcessError:
        raise Refused(f"{NOTES} is missing. It tells the users what is new.") from None
    if version not in noted_versions(source):
        raise Refused(
            f"{NOTES} has no notes for {version}. Write what is new for the users, bring it to main and"
            " then to the release branch."
        )


def database_version(ref: str) -> int:
    return steps(git("show", f"{ref}:{SCHEMA}"))


def notes_for(text: str) -> str:
    version = parse(text)
    if not version:
        raise Refused(f"“{text}” is no version. It has to look like this: 1.0.1")
    before = next((other for other in reversed(versions()) if other < version), None)
    database = database_version("HEAD")
    if before is None:
        changes = "First version."
        data = f"Version {database}."
    else:
        changes = git("log", "--no-merges", "--format=- %s", f"{tag(before)}..HEAD")
        changes = changes or "Rebuilt without changes to the app."
        old = database_version(tag(before))
        data = f"Unchanged, version {database}."
        if old != database:
            data = f"Version {old} becomes {database}. Going back needs a backup from before the update."
    return "\n\n".join(
        (
            "## Changes",
            changes,
            "## For the rollout",
            "<!-- What has to be done or observed. Otherwise: Nothing. -->",
            "## Database",
            data,
        )
    )


def main(args: list[str]) -> None:
    match args:
        case ["version", branch]:
            version = version_for(branch)
            require_notes(version)
            print(version)
        case ["notes", version]:
            print(notes_for(version))
        case _:
            raise Refused("Use: python3 scripts/release.py version <branch> | notes <version>")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Refused as reason:
        sys.exit(str(reason))
