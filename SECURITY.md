# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use **Report a vulnerability** on the
[Security tab](https://github.com/hartingsdev/peoplebase/security/advisories/new) of this repository instead. It opens
a private conversation with the maintainers.

Helpful in a report: what you found, the steps to reproduce it, which version it affects (shown at the bottom of the
settings and on "About and licences") and what an attacker could do with it. Never include real keys, passwords,
tokens or contacts; a test installation with made-up people is enough (`uv run python scripts/preview.py`).

You will get an answer within a few days. A fix is prepared privately, released as a patch version of the newest
release (see [CONTRIBUTING.md](CONTRIBUTING.md#releases)) and then described in its release notes.

## Supported versions

Only the newest release receives fixes. Older `release/x.y` branches get a security fix only if the maintainers say so
for that release.

## What counts

Anything that lets someone see or change the contacts of another account, skip signing in, read an app password, API
key or token, reach the data over CardDAV or MCP without the right access, or run code on the server. How the app is
meant to be run safely (HTTPS, a reverse proxy, backups, ending access) is described in
[docs/operations.md](docs/operations.md); a deployment that ignores it is not a vulnerability of the app.
