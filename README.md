<div align="center">

<img src="src/peoplebase/static/logo.svg" alt="" width="96">

# Peoplebase

**Your people, and how you know them.**

Keep contacts and birthdays on all your devices, see who belongs to whom, and remember what you did together.

[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)
[![Release](https://img.shields.io/github/v/release/hartingsdev/peoplebase)](https://github.com/hartingsdev/peoplebase/releases)
[![Tests](https://github.com/hartingsdev/peoplebase/actions/workflows/image.yml/badge.svg?branch=main)](https://github.com/hartingsdev/peoplebase/actions/workflows/image.yml)

<p>
<img src="docs/screenshots/home.png" alt="The start page: the days around today with the faces of the people you met, and the birthdays and anniversaries coming up" width="200">
<img src="docs/screenshots/people.png" alt="All contacts from A to Z, each with a line on how you know them" width="200">
<img src="docs/screenshots/person.png" alt="One person with buttons to call or write, how you know each other and what you did together" width="200">
<img src="docs/screenshots/network.png" alt="The network: a family tree across three generations, with friends and colleagues around it" width="200">
</p>

</div>

Peoplebase is a small contact manager you host yourself. It works in the browser on phone and desktop, syncs with your devices over CardDAV and lets an AI help. Everyone who signs in has an account of their own, and nobody sees anything of the others.

## What you can do

| | |
|---|---|
| 👤 **Contacts** | Numbers, emails and addresses, photos, circles such as family or work, notes, gift ideas, pets and links. |
| 🤝 **How you know each other** | Where and when you met and who introduced you, so that you still know in ten years. |
| 🕸️ **Who belongs to whom** | Relationships read correctly from both sides, and families appear as family trees in the network. |
| 🎂 **Birthdays** | A calendar on your devices, also without a year or on 29 February. Anniversaries show up too. |
| 📅 **Moments** | What you did together: met up, called or wrote, with date, place and everyone who was there. The last contact with someone is on their page, and the list can be sorted by it. |
| 🧩 **Facts and interests** | Short lines such as “allergic to cats”, and keywords that lead to everyone who shares them. |
| ✅ **Promises** | What you said you would do, with an optional date, ticked off with one click. |
| 📱 **On your devices** | Two-way sync, tried with DAVx5 on Android and with eM Client. |
| 🗂️ **Not everyone everywhere** | Keep people off the devices or the birthday calendar, one by one or by rules, and archive those who are history. |
| 🤖 **An AI can help** | Ask Claude or another AI who has a birthday soon, or let it enter what you tell it. |
| ↩️ **Nothing gets lost** | Every change is in the history and can be undone. Duplicates are found and can be merged. |
| 🔒 **Yours** | Runs on your server, no tracking, no ads. Export everything in an open format. |

It speaks English and German, follows your device into light and dark, and works with the keyboard.

## Run it yourself

You need a server with Docker, a domain with HTTPS through a reverse proxy, and an OpenID Connect provider for signing in (for example authentik). **Everyone your provider lets through to Peoplebase gets an account**, so restrict it there to the people who should have one.

**1. Create `peoplebase.env`** with your values:

```sh
ORIGIN=https://people.example.org
OIDC_ISSUER=https://id.example.org/application/o/peoplebase/
OIDC_CLIENT_ID=<client ID from your provider>
OIDC_CLIENT_SECRET=<client secret from your provider>
TRUSTED_PROXIES=1
```

At your provider, the redirect address of the client is `https://people.example.org/login/callback`. It also needs an RSA key for signing and the scopes `openid`, `profile` and `offline_access`.

**2. Start it** with the newest version from the [releases](https://github.com/hartingsdev/peoplebase/releases) (1.0.1 here):

```sh
docker run -d --name peoplebase --restart unless-stopped \
  --env-file peoplebase.env \
  -p 127.0.0.1:8000:8000 \
  -v peoplebase-data:/data \
  ghcr.io/hartingsdev/peoplebase:1.0.1
```

There is no `latest` tag: you choose when to update by starting the next version. Each release also names its image with the digest, for a Compose file that pins it exactly. To build the image yourself instead, see [development](docs/development.md#building-the-image-yourself).

**3. Point your reverse proxy** at port 8000 and open your address. Don't put another sign-in in front of it, that would lock out sync and AI.

Everything is in the volume `peoplebase-data`. There are no automatic backups, so back it up yourself. The [operations guide](docs/operations.md) has the details: [variables](docs/operations.md), [backups](docs/operations.md#backup), [the admin page](docs/operations.md#admin-page) and [updating](docs/operations.md#updating).

### Just want to look around?

With [uv](https://docs.astral.sh/uv/), this starts the app on http://localhost:8000 with made-up people and a test sign-in:

```sh
uv run python scripts/preview.py
```

## Connecting your devices

Create an app password under "Settings" and use the address `<ORIGIN>/dav/`, where `<ORIGIN>` is the public address of the app. The user name is the one from your provider.

In DAVx5, set "Contact group method" to "Groups are per-contact categories" before the first sync. With the default, the phone doesn't show the circles and editing a contact there removes them.

## Connecting an AI

- **Claude:** add a custom connector with the address `<ORIGIN>/mcp` and enter the client ID that "Settings" shows. We recommend [a client of its own for agents](docs/operations.md#a-client-of-their-own-for-ai-agents).
- **Other AI programs and scripts:** create an API key under "Settings" and send it as a bearer token to `<ORIGIN>/mcp`, or to `<ORIGIN>/export` to download everything.

An AI can search, add and change contacts, relationships and moments. It can't erase anyone for good.

## Help and contributing

- Something broken or missing? [Open an issue](https://github.com/hartingsdev/peoplebase/issues/new).
- A security problem? Please report it privately, see [SECURITY.md](SECURITY.md).
- Want to change the code? Start with [development](docs/development.md) and [CONTRIBUTING.md](CONTRIBUTING.md). More documents are listed in [docs](docs/README.md).

## License

Copyright (C) 2026 Peoplebase contributors. Peoplebase is free software under the [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0-only): you may use, change and share it, and everything you pass on, or offer to others over a network, has to stay under the same licence with its source available. If you run a changed version, point `SOURCE_URL` in `src/peoplebase/about.py` at its source; the page "About and licences" links there.

The packages it uses and their licences are listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) (`uv run python scripts/notices.py` updates it). The font Inter comes with its own licence in [`OFL.txt`](src/peoplebase/static/fonts/OFL.txt). To report a security problem, see [SECURITY.md](SECURITY.md).
