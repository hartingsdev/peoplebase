# Operations

One container, one data folder (`/data`), port 8000, behind a reverse proxy with HTTPS. The app protects all its routes itself. An additional sign-in at the proxy would lock out sync and AI.

| Variable | Meaning |
|---|---|
| `ORIGIN` | Public address, for example `https://peoplebase.example.org` |
| `OIDC_ISSUER` | Issuer, exactly as in the discovery document, including the trailing slash |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | Confidential client at the identity provider |
| `MCP_OIDC_ISSUER`, `MCP_OIDC_CLIENT_ID` | Optional: a client of their own for AI agents, see below. Set both or neither. |
| `TRUSTED_PROXIES` | How many reverse proxies stand in front of the app, usually 1. The admin page then counts wrong tokens per visitor from the last entries of `X-Forwarded-For`. Without it, all visitors share the proxy's address. |
| `DATA_DIR` | Data folder, `/data` in the container |
| `ADMIN_TOKEN` | Optional: switches on the admin page, see [below](#admin-page) |
| `FEEDBACK_APP_ID`, `FEEDBACK_APP_KEY_FILE` | Optional: "Feedback" in the menu creates the issue itself, see [below](#feedback). Set both or neither. |
| `APP_VERSION` | Comes with the image, don't set it |

**Who gets in is decided by the identity provider.** Everyone it lets through to this application gets an account of their own at the first sign-in, empty at first. So restrict the application there to the people who should have one.

The ID of a person there (`sub`) is all that connects them to their account. If it changes, for example because of another provider or subject mode, they get a new, empty account at the next sign-in. If somebody else ever gets the same ID, they get the account.

In the identity provider (Authentik) the client needs:

- the redirect URI `<ORIGIN>/login/callback`
- an RSA key for signing and the scopes `openid`, `profile`, `offline_access`

## Feedback

"Feedback" in the menu turns a bug or an idea into a **public** issue in the repository that `SOURCE_URL` in `about.py` names. Without any setting, the app offers a filled-in link, and whoever reports needs a GitHub account. To let the app create the issue itself:

1. Create a [GitHub App](https://github.com/settings/apps/new) with one repository permission, **Issues: read and write**, and no webhook.
2. Install it on that repository only.
3. Make a private key and put the file where the container can read it, outside the data folder and never into a repository.
4. Set `FEEDBACK_APP_ID` to the app's ID and `FEEDBACK_APP_KEY_FILE` to the path of the key.

The app needs to reach `api.github.com`. Each account can send five reports an hour. Nothing is stored.

### A client of their own for AI agents

Recommended, because an agent then never gets the secret of the browser's client, and you can end its access alone. Create a second application with a provider of its own, for example `peoplebase-agent`:

- **public** client, so it has no secret, with PKCE
- the redirect URI of the agent, for Claude `https://claude.ai/api/mcp/auth_callback`
- the same signing key, the same scopes and the same subject mode as the first client, because the ID of a person (`sub`) decides which account an agent reaches. Restrict it to the same people.

```
MCP_OIDC_ISSUER=https://id.example.org/application/o/peoplebase-agent/
MCP_OIDC_CLIENT_ID=<client ID of the second client>
```

Tokens of the first client then no longer open `/mcp` and `/export`. "Settings" shows the client ID to enter in the agent. Both issuers have to be at the same provider, otherwise the app doesn't start: elsewhere somebody else could have the same ID. An agent only gets in for people who have signed in with the browser once.

Without these two variables, agents use the first client. It then also needs their redirect URI, and they need its secret.

## Access

| Who | Address | Sign-in |
|---|---|---|
| Browser | `<ORIGIN>` | OAuth |
| eM Client, DAVx5 | `<ORIGIN>/dav/` | The user name is the one from the identity provider, but only the app password from "Settings" counts |
| Claude | `<ORIGIN>/mcp` | OAuth with the client ID for agents, without a secret |
| Other AI programs | `<ORIGIN>/mcp` | API key as a bearer token |
| Scripts | `<ORIGIN>/export` | API key as a bearer token |

In DAVx5, set "Contact group method" to "Groups are per-contact categories". The default is "Groups are separate vCards": then the phone doesn't show the circles, and every contact edited on the phone loses them. Google Calendar shows the birthday calendar only after the new account has been switched on under Settings → Manage accounts.

## Backup

Everything is in the data folder. Every account has a folder there, `accounts/<id>/`: the vCards under `radicale/`, the rest in `peoplebase.sqlite`. Stop the service briefly for a file backup. An export contains all contacts, extras and relationships, but neither history nor access keys. On the command line `peoplebase export <file>` does the same, with `--account <id>` if there are several. Without that it lists them with their names.

A deleted contact is erased for good after 30 days, when the app starts and every night at three. Before that, it can be brought back on the page "History", which names the day. Someone you erase for good, by hand or after these 30 days, is gone from the data folder at once, but stays in backups and exports made before, until those are deleted. Restoring such a backup brings them back.

## Admin page

`<ORIGIN>/admin` shows every account with the number of contacts, devices and keys, the last activity and the size of its folder, nothing of what is in the contacts. Below that the jobs, today only erasing deleted contacts, with the next planned time, a button "Run now", and the last 50 runs with what they did. The runs are kept in `jobs.json` in the data folder.

The page has no account. Like Vaultwarden it is opened with a token of its own, `ADMIN_TOKEN`, and without that variable it doesn't exist (404). Make a hash of the token, so that it isn't in the environment in plain text:

```sh
docker compose run --rm peoplebase peoplebase admin-token   # or: uv run peoplebase admin-token
```

It asks for a token, or makes a random one if you just press Enter, and prints a line `scrypt$…` for `ADMIN_TOKEN`. In a Compose file every `$` has to be written as `$$`; in an env file it stays as it is. A token in plain text works too, but the log warns about it at the start.

Signing in as admin opens no account, and an account's session doesn't open the admin page. The admin session ends after an hour, on "Sign out" or when the app restarts. After 5 wrong tokens from the same address within 15 minutes, that address has to wait. Behind a reverse proxy, set `TRUSTED_PROXIES` to the number of proxies (usually 1). Otherwise every visitor has the proxy's address, and somebody guessing would lock you out too. The app only believes the entries that these proxies add at the end of `X-Forwarded-For`.

## Removing an account

Taking somebody out of the application at the identity provider only keeps them from signing in again. Their browser session still works for up to 30 days, an agent as long as the identity provider renews its token, and app passwords and API keys until they expire, which many never do. To end everything, stop the service, move the folder of the account out of `accounts/` and start again. If there are several accounts, `peoplebase export <file>` without `--account` says which folder belongs to whom.

## A damaged account

An account whose data can't be read at the start is left out, and the log says which one and why (`The account <id> can't be opened`). Everyone else can go on working. Devices and agents of that account are turned away until it is repaired, for example from the backup, and the service has been started again. A database of a newer version still stops the whole app, see [Going back](#going-back).

## The image

Every version has an image of its own, `ghcr.io/<owner>/<repository>:<version>`. GitHub builds it from a release branch, after all tests and a trial start (see [CONTRIBUTING.md](../CONTRIBUTING.md#releases)). The release on GitHub names it with its digest, in the form that belongs in the Compose file:

```yaml
    image: ghcr.io/<owner>/<repository>:1.0.0@sha256:<digest>
```

A version is never replaced, and there are no moving tags such as `1.0` or `latest`: which version runs is decided on the server. Whether the image can be pulled without signing in is set on the package in GitHub, apart from the repository. If the package is private, the server needs `docker login ghcr.io` once, with a token that may only read packages (`read:packages`).

The app runs as user and group 10001 and writes only to `/data`, so a folder mounted there has to belong to 10001. Recommended:

- **Memory limit 1 GB.** Idle it needs about 90 MB, a photo from a phone about 150 MB, the largest pictures it accepts up to 700 MB for a moment.
- **No privileges:** `cap_drop: [ALL]` and `no-new-privileges`.
- **Read-only file system**, if you like. Uploads then need `/tmp` as a tmpfs.

Stopping takes up to about 4 seconds, because open requests get 3 seconds to finish.

The first release is still to come, until then there is no image.

## Versions

Which version is running is in the log at startup (`Peoplebase 1.0.0, database version 6`), at the bottom of the page "Settings", in what the MCP server says about itself and in the label `org.opencontainers.image.version` of the image. `/healthz` doesn't name it, because it is public. An app that was not built as a release shows date and commit, or `development`.

| What changes | What it means | Way back |
|---|---|---|
| `1.0.0` to `1.0.1` | Only fixes, the database stays as it is | Start the previous version again |
| `1.0.1` to `1.1.0` | Something new, perhaps another format of the database | Needs the backup from before if the format changed |
| `1.1.0` to `2.0.0` | You have to do something, for example set a new variable | As above, and undo what you did |

## Updating

1. Read the notes of all versions in between, under "Releases" on GitHub. They say what to do and whether the database changes.
2. Choose the **newest** version of the line you want. An older one can lack a fix that you already have.
3. Stop the service and back up the whole data folder.
4. Enter the line from the release and start. If the database needs another format, the app converts it now.
5. Check the version in the log or under "Settings", and sync a device.

The app also keeps one copy of each account's database from before the conversion next to it, for example `peoplebase.sqlite.v1`. The next conversion replaces that copy. It doesn't replace a backup: it is on the same disk and doesn't contain the vCards.

## Going back

Enter the line of the previous version.

- **The database version is the same** (always, if only the last number differs): just start it. One exception: versions before 1.4 don't know circles chosen for the devices and would send everybody there. Untick the circles under "What goes to your devices" first.
- **The database version is different:** the older app refuses to start and says so. Stop the service and restore the backup from before the update, then start the older version. What was changed since then is missing.

Without a backup, you can put the copy in the place of `peoplebase.sqlite`. Then the contacts themselves are up to date, because the vCards have no version, but relationships, entries and everything else that was changed in the app since the update are missing.
