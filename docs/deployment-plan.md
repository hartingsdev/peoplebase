# Deployment plan: charlie

Plan only, nothing of this is done. The app is improved first. Written on 20 December 2026. Delete this file once the app is live.

The pattern is the one of Boardrobe: GitHub Actions builds the image, the private GitHub registry (ghcr.io) holds it, and the `infrastructure` repository pins it by digest and deploys it with pyinfra. Nothing updates itself.

## Decided (20 December 2026)

- **Address:** `contacts.hartings.cloud`, taken over from Monica. Both run on charlie, so it is a change of the route, not of DNS.
- **Order:** Boardrobe is live, so the registry, the sign-in and the backup are proven ways.
- **Existing contacts:** Claude creates all contacts and relationships itself, completely. The user copies nothing. There is still no import in the software.

## 1. Image (this repository)

- Workflow `.github/workflows/image.yml`, modelled on Boardrobe: actions pinned by SHA, ruff, pytest with Chromium, build, trial run of the container, push only from `main`.
- Trial run: healthy, user 10001, `/data` writable, clean stop, second start on existing data, all with a limit on memory. This is also the first build of the `Dockerfile` ever.
- Tag `<date>-<commit, 12 characters>`. The summary of the run prints the tag with its digest.
- Check first: the repository uses SHA-256. `actions/checkout` and the link between package and repository have to cope with that. If they don't, go back to SHA-1 before anything depends on it.
- `gh` can read the run and its digest. If GitHub refuses the workflow file, the user adds the `workflow` scope.
- AI agents get their own public client without a secret, one per app and named `-agent` because it is not tied to Claude, so the web client no longer opens `/mcp`. That needs two settings more in the app (`MCP_OIDC_ISSUER`, `MCP_OIDC_CLIENT_ID`), test first.

## 2. Configuration (`infrastructure` repository)

- `apps/peoplebase/`: `app.py`, `compose.yml.j2`, `route.yml.j2`, with tests, and the name in `deploys/__init__.py`.
  - No published port, all capabilities dropped, memory limit measured in step 1, `./data` owned by 10001.
  - Route without forward auth: devices and Claude sign in to the app itself.
  - Outgoing traffic only for the sign-in through Authentik (`peoplebase_egress`).
- `app.env` holds `OIDC_CLIENT_SECRET` and `OIDC_SUBJECT`, both from `secrets/peoplebase.sops.json`. The app creates its session secret in the data folder.
- Registry login: the existing `secrets/ghcr.sops.json`. Check that the token may read this package too.
- Authentik blueprints: `peoplebase.yaml`, confidential client for the browser with `/login/callback`, and `peoplebase-agent.yaml`, public client `peoplebase-agent` with `https://claude.ai/api/mcp/auth_callback`. Both for a group with the user only, with signing key and the scopes `openid`, `profile`, `offline_access`.
- `peoplebase_domain` becomes `contacts.hartings.cloud`. Monica loses its route in the same change, but its containers, data and backup stay.
- Backup job `peoplebase` with its own restic key. It stops the app for a moment, because the vCards and `peoplebase.sqlite` belong together.
- Monitoring: the existing check `contacts` moves to `/healthz`, and the backup joins the list of expected jobs.

## 3. Switch

Each step that changes a server needs its own approval, with a dry run before. Reading Monica's data needs one too.

1. Authentik on bravo: blueprints and client secret.
2. Fresh backup of Monica. Claude reads the contacts from it: names, contact methods, addresses, birthdays, notes, how met, photos and relationships. They are stored only in a private folder outside all repositories and deleted after the acceptance.
3. The user removes the Monica accounts from eM Client and DAVx5. Otherwise they would go on asking the same address with old access.
4. charlie: Monica's route goes, Peoplebase starts deliberately empty (`peoplebase_empty=true`) at `contacts.hartings.cloud`.
5. Sign in once without `OIDC_SUBJECT`. The page refuses and shows the ID. Put it into SOPS and deploy again.
6. Trial with one made-up contact in eM Client and DAVx5 as in [device-trial.md](device-trial.md), then delete it. Check that Traefik passes `PROPFIND` and `REPORT` and that `/.well-known/carddav` leads to the address book.

## 4. Claude creates the contacts

- Claude uses the normal interface (`create_contact`, `set_relationship`, `set_entry`), so every change is in the history. Photos have no tool there yet, two contacts had one: upload them in the browser or add a tool.
- Duplicates and the repeated birthdays from Monica are not taken over. Contacts in Monica's trash stay out. Unclear cases go to the user as one list.
- Check by comparing, not by trusting: every field of every contact against the source. On 19 December 2026 there were 38 active contacts, 48 pairs of relationships and 26 birthdays. Count again on the day.
- Afterwards the devices sync the finished address book. A second sync without changes must not change anything.

## 5. Acceptance

- Sign-in works for the user and is refused for another account.
- Claude as a connector: read, change, and refresh its access after a day.
- Restore the backup into a scratch folder.
- After two weeks without trouble, decide about removing Monica and its data.

## Updates and going back

New version: take tag and digest from the workflow, change the line in `compose.yml.j2`, back up, deploy. Going back means the previous digest, plus the backup if the data format changed.

Back to Monica: give it its route again. Its data is unchanged, but changes made in Peoplebase since then are not in it.
