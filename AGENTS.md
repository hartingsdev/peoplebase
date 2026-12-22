# Peoplebase: instructions for coding agents

Peoplebase is a private contact manager: contacts, birthdays, relationships and moments, in the browser, on the devices over CardDAV and for an AI over MCP. Everyone who signs in has an account of their own. Python 3.12, Starlette, SQLite, embedded Radicale, one container.

Read [docs/requirements-and-design.md](docs/requirements-and-design.md) before you change behaviour: it says what was decided and why. Keep it up to date. Setup is in [docs/development.md](docs/development.md), working and releasing in [CONTRIBUTING.md](CONTRIBUTING.md), running it in [docs/operations.md](docs/operations.md), the index of all documents in [docs/README.md](docs/README.md).

## Commands

```sh
uv sync
uv run pytest tests/test_merging.py                  # the tests a change needs
uv run ruff check . && uv run ruff format --check .
uv run python scripts/preview.py --samples           # the app with made-up people on http://localhost:8000
```

The tests in the browser need `uv run playwright install chromium` once.

**Locally, run only the tests the change needs**, plus `tests/test_english_only.py` if you wrote text. GitHub runs all of them on every push, except one that changes only Markdown. Run everything locally only if a change can affect everything.

## Where things are

| Path | Contents |
|---|---|
| `src/peoplebase/app.py`, `cli.py` | Puts the service together, environment variables; the commands `serve`, `export`, `admin-token` |
| `src/peoplebase/accounts.py` | One folder, store and service per person, and who a key or password belongs to |
| `src/peoplebase/service.py` | All actions. Web, MCP and export use the same ones. |
| `src/peoplebase/vcard.py` | Reads and changes vCards without touching unknown fields |
| `src/peoplebase/dav.py` | Sync with the devices: embedded Radicale behind it, app passwords, history, the birthday calendar |
| `src/peoplebase/presence.py` | Who goes to the devices and into the birthday calendar |
| `src/peoplebase/store.py`, `schema.py` | What the app itself stores in SQLite, and the numbered steps of the database |
| `src/peoplebase/photo_archive.py`, `photos.py` | Every photo in the history only once; shrinking uploaded photos |
| `src/peoplebase/changes.py` | What a line in the history changed, field by field |
| `src/peoplebase/entries.py`, `relationships.py`, `dates.py` | Kinds of entries and relationships, imprecise dates |
| `src/peoplebase/duplicates.py`, `text.py`, `merging.py` | Finding duplicates, comparing names and numbers, merging |
| `src/peoplebase/mcp_server.py` | Tools for an AI at `/mcp` |
| `src/peoplebase/web.py`, `forms.py`, `templates/`, `static/` | Interface |
| `src/peoplebase/auth.py` | Sign-in with OpenID Connect, OAuth tokens and API keys |
| `src/peoplebase/admin.py`, `jobs.py` | Admin page; work the app does by itself, such as erasing deleted contacts |
| `src/peoplebase/i18n.py`, `locales/` | Languages |
| `src/peoplebase/whats_new.py` | The notes of every version for the page "What's new", see [CONTRIBUTING.md](CONTRIBUTING.md#releases) |
| `src/peoplebase/about.py`, `licenses.json` | The page "About and licences": where the source is (`SOURCE_URL`), the packages it ships with |
| `tests/` | Tests; `helpers.py`, `identity_provider.py` and `walkthrough.py` are shared by them |
| `scripts/preview.py` | The app with made-up people, see [development](docs/development.md#preview) |
| `scripts/notices.py` | Writes `THIRD-PARTY-NOTICES.md` and `licenses.json`; run it after changing dependencies |
| `scripts/release.py`, `.github/` | Releases and the workflows, see [CONTRIBUTING.md](CONTRIBUTING.md#releases) |

## Rules

**One rule, every way in**
- Rules belong in `service.py` and the modules below it, so that web and MCP behave the same. A new field usually has to be added to the form, MCP, history, search, merging and export. Tests report some of the gaps, not all.
- What can't be undone, such as erasing for good, is not offered over MCP.
- The descriptions of the MCP tools are instructions for an AI. Keep them in step with the behaviour.

**Accounts**
- Nobody sees or changes anything of another account, on no way in. `tests/test_accounts.py` checks it, a new way in needs a test there.
- Only `accounts.py` and whoever handles a request first (`site` in `web.py`, `TokenVerifier`, `Accounts.sync`, `account()` in `mcp_server.py`, the export in `cli.py`) know that there are several. Everything else gets the objects of one account. No global state that belongs to a person: the language is a context variable for that reason.

**Data**
- The vCards are the only source of contact data. Don't keep a second copy in SQLite. Unknown fields of a card always survive.
- Every change to contacts, relationships and entries is in the history and can be undone. Erasing for good is the only exception.
- What a device sends is never refused because the app finds it implausible. Such rules apply only in the browser and over MCP.
- Never change a step in `schema.py` that is on `main`. Append a new one to `STEPS` and test it with an older database (`tests/test_schema.py`). `STEPS` stays a plain tuple, `scripts/release.py` reads it without running it.

**Interface**
- Links and forms work without JavaScript, only the network needs it. JavaScript makes them more pleasant.
- The Content-Security-Policy is strict: no inline scripts or styles, nothing from other servers. Fonts and icons ship with the app.
- It has to work on a phone, with the keyboard, and in light and dark.

**Tests**
- Test first: new behaviour and every fixed bug begin with a test that fails. Check refusals too.
- Only made-up people.

**Privacy**
- Secrets, real contacts, exports and databases never get into the repository, an issue or a log.
- Never use the live app or its connector for trying something out. Use the preview.
- In documents and tests the address is `example.org`. The repository is public: no real host names, servers or addresses of an installation.

## Language and style

- Everything is in English: code, comments, documents, commits, issues. German is only in `src/peoplebase/locales/de.json`, `tests/test_english_only.py` checks that. Every new text of the interface is written as `t("…")` or `q("…")` and needs its translation there.
- Plain words. An error message says what is wrong and what to do.
- Small and readable code. Comments explain why, not what. ruff formats it.

## Git and releases

- Commit subjects: `feat: …`, `fix: …`, `docs: …`, `test: …`, `ci: …`, `chore: …`. A `!` marks a change that forces whoever runs the app to act.
- Small changes may go straight to `main`, larger ones go through a pull request. Never rewrite what has been pushed. Push or merge only if the person you work for has said so.
- Use `gh` for everything on GitHub (issues, pull requests, CI), not the browser. After a push, check the run and fix red CI before you report the work as done.
- Sign commits with the owner's own SSH key from their agent (`SSH_AUTH_SOCK=$HOME/.ssh/wsl2-ssh-agent.sock`). Never create a key or switch agents; if signing fails, stop and say so.
- The preview uses the fixed port 8000. Check that it is free before you start it, stop only a preview you started yourself, and restart it after changing code so that you look at the current version.
- **Never create a release branch or push to one unless the owner has said so for exactly this release.** Every push to `release/x.y` becomes a version at once.
- A fix goes to `main` first, then `git cherry-pick -x` to the release branch. It must not touch `schema.py` and needs no new required variable.
- Nobody sets tags by hand. Nothing is deployed from this repository.
- The repository uses Git's SHA-256 object format, some tools can't read it.
