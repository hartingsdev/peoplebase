# Working on Peoplebase

The local setup is in [docs/development.md](docs/development.md). The rules for code, interface and data are in [AGENTS.md](AGENTS.md), they apply to people and AI agents alike.

> **Not proven yet:** the release workflow has only been tried out locally, it has not run on GitHub. Remove this note after the first release.

## From the idea to the live app

1. **Issue.** Write down bugs and ideas as an issue. Small things don't need one.
2. **Change.** Small changes may go straight to `main`. For larger ones a branch and a pull request are recommended: the tests then run before the change is on `main`. Write "Closes #12" in the description, then the issue closes with the merge.
3. **Tests.** GitHub runs all of them on every push and builds the image as a trial, except for a push that changes only Markdown. Nothing is uploaded.
4. **Release.** When enough has come together, create a release branch from `main`, see below.
5. **Rollout.** Nothing goes live by itself. The server gets a version when its owner decides so, see [docs/operations.md](docs/operations.md#updating).

## Releases

A version is a fixed state of the app with a number, for example `1.0.0`. Only versions are installed on the server. **You create a branch, GitHub does the rest:** it runs the tests, builds the image, starts it as a trial, sets the tag, uploads the image and prepares a draft of the release. If a test fails, there is no version, and the number stays free.

The tag is the only source of the number. The `version` in `pyproject.toml` has no meaning and stays as it is.

| Number | When |
|---|---|
| `2.0.0` | Whoever runs or uses the app has to do something: a new required variable, a changed sign-in, devices to connect again, an incompatible change to MCP or the export |
| `1.1.0` | Everything else that is new on `main`, with or without a new step of the database |
| `1.0.1` | Only fixes for `1.0`, without a step of the database and without a new required variable |

**What's new.** Before a version is released, `src/peoplebase/whats_new.py` needs its notes, written for the people who use the app: plain words, only what they notice, with the German text in `locales/de.json`. A version without notes is refused before it gets a tag. That also holds for a fix: add its notes on `main` and carry them over with the fix.

**New version.** Create the branch `release/1.1` from `main`: on GitHub under "Branches" → "New branch", or with

```sh
git fetch origin
git push origin origin/main:refs/heads/release/1.1
```

This becomes `1.1.0`. Then open the draft under "Releases", fill in "For the rollout" and publish it. The line under "Image" is what the server needs.

**Fix for an older version.** Bring it to `main` first, then carry it over. This push becomes `1.0.1`:

```sh
git fetch origin
git switch release/1.0 && git pull --ff-only
git cherry-pick -x <commit>
git push origin release/1.0
```

- Every push to a release branch becomes a version at once. If the fix needed changes to fit, let the tests run on another branch first.
- If the code no longer exists on `main`, make the fix on the release branch directly.
- Update a vulnerable package on the release branch itself with `uv lock --upgrade-package <name>` instead of carrying over `uv.lock`.
- If only Python or Debian in the image needs the fix, an empty commit is enough: `git commit --allow-empty -m "fix: Rebuild with the current base image"`. If the Dockerfile pins the base image by digest, change the digest instead.
- A release branch only grows. It is never rewritten and never merged back, and nobody sets, moves or deletes tags by hand.

**If a run fails:** before the tag, repair the cause and push again, the number is the same. After the tag, for example during the upload, use "Re-run failed jobs": the commit keeps its version, and what already exists is left alone.

The line that is live gets security fixes and serious bug fixes until its successor has been running for two weeks.

### Why a fix must not contain a step of the database

The database remembers only one number: how many of the `STEPS` in `src/peoplebase/schema.py` it has behind it. Suppose `1.0` has 6 steps and `main` already has 8. If `1.0.1` brought along a step of its own, it would be number 7. A later update to `1.1` would see a 7, skip **its own** step 7 and only run step 8. Columns would be missing, without any message.

That is why GitHub refuses a fix in which `schema.py` differs from `x.y.0` in any way. Solve it in other code, or release the next minor version.

## Setting up Git

The repository uses the SHA-256 object format. If your Git or editor can't read it, update it first.

## License of contributions

Peoplebase is licensed under the [GNU Affero General Public License, version 3](LICENSE). By opening a pull request you agree that your contribution is offered under the same terms, and that you have the right to do so. Nothing else is signed. A new dependency the app needs at run time must have a licence that works with the AGPL (MIT, ISC, BSD, Apache-2.0, MPL-2.0 and the GPL-3.0 do); run `uv run python scripts/notices.py` afterwards, otherwise `tests/test_about.py` fails.

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md).

Don't put secrets or real contacts into issues, pull requests or logs, not even in a draft or a closed one. If a secret ends up in a commit, deleting it is not enough: replace it.
