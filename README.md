# Peoplebase

A small contact manager for one person: contacts, birthdays, relationships and how you know each other. You maintain contacts on your phone (DAVx5), in eM Client or in the browser, relationships in the browser, and an AI can do all of it.

What it should do and how it is built is described in [docs/requirements-and-design.md](docs/requirements-and-design.md). The trial with the real apps is in [docs/device-trial.md](docs/device-trial.md).

## Development

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

The tests start the whole app including an identity provider on this computer and use only made-up contacts.

### Preview

```sh
uv run python scripts/preview.py
```

Starts <http://localhost:8000> with made-up contacts and a test identity provider that lets everyone in. It can only be reached from this computer. `--samples` adds missing sample people. `--lang de` switches the preview to German, `--lang en` to English.

### Languages

There is one language for the whole installation. The default is English, and you switch it on the page "Settings". The English texts are in the code and in the templates as `t("…")` or `q("…")`, every other language is a file in `src/peoplebase/locales`.

To add a language, copy `de.json`, for example to `fr.json`, and translate the right-hand sides. The entry `English` says what the language calls itself. That is all, the switch then offers it. `uv run pytest tests/test_i18n.py` reports missing and unused texts and wrong placeholders.

Everything else in the repository is in English. `tests/test_english_only.py` checks that and lists the exceptions.

## Operation

One container, one data folder (`/data`), port 8000, behind a reverse proxy with HTTPS. The app protects all its routes itself. An additional sign-in at the proxy would lock out sync and AI.

| Variable | Meaning |
|---|---|
| `ORIGIN` | Public address, for example `https://peoplebase.example.org` |
| `OIDC_ISSUER` | Issuer, exactly as in the discovery document, including the trailing slash |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | Confidential client at the identity provider |
| `OIDC_SUBJECT` | ID (`sub`) of the one account with access. If it is missing, nobody gets in. |
| `DATA_DIR` | Data folder, `/data` in the container |

To find out your own ID, start without `OIDC_SUBJECT` and sign in. The page turns you away and tells you the ID.

In the identity provider (Authentik) the client needs:

- the redirect URIs `<ORIGIN>/login/callback` and, for Claude, `https://claude.ai/api/mcp/auth_callback`
- an RSA key for signing and the scopes `openid`, `profile`, `offline_access`

### Access

| Who | Address | Sign-in |
|---|---|---|
| Browser | `<ORIGIN>` | OAuth |
| eM Client, DAVx5 | `<ORIGIN>/dav/` | User `me`, app password from "Settings" |
| Claude | `<ORIGIN>/mcp` | OAuth with client ID and secret |
| Other AI programs | `<ORIGIN>/mcp` | API key as a bearer token |
| Scripts | `<ORIGIN>/export` | API key as a bearer token |

### Backup

Everything is in the data folder: the vCards under `radicale/`, the rest in `peoplebase.sqlite`. Stop the service briefly for a file backup. An export contains all contacts, extras and relationships, but neither history nor access keys.

Someone you erase for good on the page "History" is gone from the data folder at once, but stays in backups and exports made before, until those are deleted. Restoring such a backup brings them back.

### Updates

The database has a version. When a new version of the app needs another format, it converts the file at start and keeps one copy from before next to it, for example `peoplebase.sqlite.v1`. The next conversion replaces that copy. An app that is older than the database refuses to start and says so.

To go back to an older app, stop the service and either restore the backup from before the update or put the copy in the place of `peoplebase.sqlite`. The vCards have no version, but what was changed in the app since the update is missing then. The copy doesn't replace a backup, it is on the same disk.
