# Deployment plan: charlie

Written on 20 December 2026. The workflows of step 1 are written, everything else is only a plan. The app is improved first. Delete this file once the app is live.

The pattern is the one of Boardrobe: GitHub Actions builds an image for every version, the private GitHub registry (ghcr.io) holds it, and the `infrastructure` repository pins it by digest and deploys it with pyinfra. Nothing updates itself.

## Decided (20 December 2026)

- **Address:** `contacts.hartings.cloud`, taken over from Monica. Both run on charlie. Monica moves to an address of its own, `contacts1.hartings.cloud`, and keeps running there.
- **Order:** Boardrobe is live, so the registry, the sign-in and the backup are proven ways.
- **Existing contacts:** Claude creates all contacts and relationships itself, completely. The user copies nothing. There is still no import in the software.

## 1. Image (this repository)

On `main` on GitHub. The release workflow has not run yet:

- Every push runs the tests, builds the image and starts it as a trial. Nothing is uploaded.
- A push to a branch `release/x.y` becomes a version: tests, image, trial start, then tag, upload and a draft of the release with the line for the server (tag and digest). How this works and why: [CONTRIBUTING.md](../CONTRIBUTING.md#releases). The image tag is the version, for example `1.0.0`.
- The repository uses SHA-256. Boardrobe does too, and GitHub Actions and ghcr.io cope with that there.

AI agents have a client of their own, public and without a secret, one per app and named `-agent` because it is not tied to Claude. The web client then no longer opens `/mcp`. The app knows it through `MCP_OIDC_ISSUER` and `MCP_OIDC_CLIENT_ID`, see [operations.md](operations.md#a-client-of-their-own-for-ai-agents).

Still to do:

- Create the first release branch, once the app is ready for the real data. Choose its number then. The first run also shows what nobody could try locally: the tag on GitHub and the upload of a package that doesn't exist yet.
- `gh` can read the run and its digest. If GitHub refuses a push with workflow files, the user adds the `workflow` scope.

## 2. Configuration (`infrastructure` repository)

- `apps/peoplebase/`: `app.py`, `compose.yml.j2`, `route.yml.j2`, with tests, and the name in `deploys/__init__.py`.
  - No published port, all capabilities dropped, memory limit 1 GB (measured, see [operations.md](operations.md#the-image)), `./data` owned by 10001.
  - Route without forward auth: devices and Claude sign in to the app itself.
  - Outgoing traffic only for the sign-in through Authentik (`peoplebase_egress`).
- `app.env` holds `OIDC_CLIENT_SECRET` from `secrets/peoplebase.sops.json`. Accounts belong to the ID that Authentik gives a person, so the slug and `sub_mode: hashed_user_id` must never change afterwards. The app creates its session secret in the data folder. `MCP_OIDC_ISSUER` and `MCP_OIDC_CLIENT_ID` are not secret.
- `ADMIN_TOKEN`, if the admin page is wanted: the hash from `peoplebase admin-token`, also in `secrets/peoplebase.sops.json` and `app.env`.
- Registry login: the existing `secrets/ghcr.sops.json`. Check that the token may read this package too.
- Authentik blueprints: `peoplebase.yaml`, confidential client for the browser with `/login/callback`, and `peoplebase-agent.yaml`, public client `peoplebase-agent` with `https://claude.ai/api/mcp/auth_callback`. Both for a group with the user only, with the same signing key, the same subject mode and the scopes `openid`, `profile`, `offline_access`.
- `peoplebase_domain` becomes `contacts.hartings.cloud`. In the same change Monica gets its new address: a DNS record, its domain and its `APP_URL`. Its containers, data and backup stay.
- Backup job `peoplebase` with its own restic key. It stops the app for a moment, because the vCards and the databases in `accounts/` belong together.
- Monitoring: the existing check `contacts` moves to `/healthz`, and the backup joins the list of expected jobs.

## 3. Switch

Each step that changes a server needs its own approval, with a dry run before. Reading Monica's data needs one too.

1. Authentik on bravo: blueprints and client secret.
2. Fresh backup of Monica. Claude reads the contacts from it: names, contact methods, addresses, birthdays, notes, how met, photos and relationships. They are stored only in a private folder outside all repositories and deleted after the acceptance.
3. The user removes the Monica accounts from eM Client and DAVx5. Otherwise they would go on asking the same address with old access.
4. charlie: Monica moves to its new address, Peoplebase starts deliberately empty (`peoplebase_empty=true`) at `contacts.hartings.cloud`.
5. Sign in with the user's account. An account outside the group must already be refused by Authentik, because the app gives everyone who comes through an account of their own.
6. Trial with one made-up contact in eM Client and DAVx5 as in [device-trial.md](device-trial.md), then delete it. Check that Traefik passes `PROPFIND` and `REPORT` and that `/.well-known/carddav` leads to the address book.

## 4. Claude creates the contacts

- Claude uses the normal interface (`create_contact`, `set_relationship`, `set_entry`), so every change is in the history. Photos have no tool there yet, two contacts had one: upload them in the browser or add a tool.
- Duplicates and the repeated birthdays from Monica are not taken over. Contacts in Monica's trash stay out. Unclear cases go to the user as one list.
- Check by comparing, not by trusting: every field of every contact against the source. On 19 December 2026 there were 38 active contacts, 48 pairs of relationships and 26 birthdays. Count again on the day.
- Afterwards the devices sync the finished address book. A second sync without changes must not change anything.

## 5. Acceptance

- Sign-in works for the user, and Authentik refuses somebody outside the group.
- Claude as a connector: read, change, and refresh its access after a day.
- Restore the backup into a scratch folder.
- After two weeks without trouble, decide about removing Monica and its data.

## Updates and going back

New version: take the line with tag and digest from the release on GitHub, change it in `compose.yml.j2`, back up, deploy. Going back means the previous line, plus the backup if the database version changed. Details are in [operations.md](operations.md#updating).

Back to Monica: it still runs at its new address. To give it back the old one, swap the two addresses again. Its data is unchanged, but changes made in Peoplebase since then are not in it.
