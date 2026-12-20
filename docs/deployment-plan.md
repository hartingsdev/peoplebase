# Deployment plan: charlie

Plan only, nothing of this is done. Written on 20 December 2026. Delete this file once the app is live.

The pattern is the one of Boardrobe: GitHub Actions builds the image, the private GitHub registry (ghcr.io) holds it, and the `infrastructure` repository pins it by digest and deploys it with pyinfra. Nothing updates itself.

## To decide

| Question | Suggestion |
|---|---|
| Address | `peoplebase.hartings.cloud`. Devices and Claude store it, so it should not change later. |
| Order | After Boardrobe is live, because it tries out the same registry login, backup and sign-in first. |
| Monica | Keep it running until the trial is accepted. Its eM Client token expires on 30 January 2027. |
| Existing contacts | No import in the software. Copy the contacts in eM Client from the Monica account to the new one, then add the relationships in the browser or with Claude. |

## 1. Image (this repository)

- Workflow `.github/workflows/image.yml`, modelled on Boardrobe: actions pinned by SHA, ruff, pytest with Chromium, build, trial run of the container, push only from `main`.
- Trial run: healthy, user 10001, `/data` writable, clean stop, second start on existing data, all with a limit on memory. This is also the first build of the `Dockerfile` ever.
- Tag `<date>-<commit, 12 characters>`. The summary of the run prints the tag with its digest.
- Check first: the repository uses SHA-256. `actions/checkout` and the link between package and repository have to cope with that. If they don't, go back to SHA-1 before anything depends on it.
- The `gh` token on the admin machine cannot see this repository. It needs read access to its Actions, or the user reads out the digest.

## 2. Configuration (`infrastructure` repository)

- `apps/peoplebase/`: `app.py`, `compose.yml.j2`, `route.yml.j2`, with tests, and the name in `deploys/__init__.py`.
  - No published port, all capabilities dropped, memory limit measured in step 1, `./data` owned by 10001.
  - Route without forward auth: devices and Claude sign in to the app itself.
  - Outgoing traffic only for the sign-in through Authentik (`peoplebase_egress`).
- `app.env` holds `OIDC_CLIENT_SECRET` and `OIDC_SUBJECT`, both from `secrets/peoplebase.sops.json`. The app creates its session secret in the data folder.
- Registry login: the existing `secrets/ghcr.sops.json`. Check that the token may read this package too.
- Authentik blueprint `peoplebase.yaml`: confidential client, group with the user only, signing key, scopes `openid`, `profile`, `offline_access`, redirect URIs `/login/callback` and `https://claude.ai/api/mcp/auth_callback`.
- Backup job `peoplebase` with its own restic key. It stops the app for a moment, because the vCards and `peoplebase.sqlite` belong together.
- Monitoring: web check on `/healthz` and the backup in the list of expected jobs.

## 3. Rollout

Each step that changes a server or DNS needs its own approval, with a dry run before.

1. DNS record for the address, if there is none.
2. Authentik on bravo: blueprint and client secret.
3. charlie: first start, deliberately empty (`peoplebase_empty=true`).
4. Sign in once without `OIDC_SUBJECT`. The page refuses and shows the ID. Put it into SOPS and deploy again.
5. Run the backup and restore it into a scratch folder.

## 4. Acceptance

- Sign-in works for the user and is refused for another account.
- Sync with eM Client and DAVx5 as in [device-trial.md](device-trial.md), first with made-up contacts. Check that Traefik passes `PROPFIND` and `REPORT` and that `/.well-known/carddav` leads to the address book.
- Claude as a connector: read, change, and refresh its access after a day.
- Then copy the real contacts, use both for two weeks, and only then decide about switching Monica off.

## Updates and going back

New version: take tag and digest from the workflow, change the line in `compose.yml.j2`, back up, deploy. Going back means the previous digest, plus the backup if the data format changed.
