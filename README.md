# Peoplebase

A small private contact manager: contacts, birthdays, relationships and how you know each other. You maintain contacts on your phone (DAVx5), in eM Client or in the browser, relationships in the browser, and an AI can do all of it.

What it should do and how it is built is described in [docs/requirements-and-design.md](docs/requirements-and-design.md). The trial with the real apps is in [docs/device-trial.md](docs/device-trial.md).

Running it, backups and updates: [docs/operations.md](docs/operations.md). Changing it and releasing versions: [CONTRIBUTING.md](CONTRIBUTING.md), for AI agents [AGENTS.md](AGENTS.md).

## Development

```sh
uv sync
uv run playwright install chromium   # once, for the tests in the browser
uv run pytest tests/test_merging.py   # the tests a change needs, GitHub runs all of them
uv run ruff check . && uv run ruff format --check .
```

The tests start the whole app including an identity provider on this computer and use only made-up contacts. `uv run pytest` runs all of them, which takes a while because most drive a real browser.

### Preview

```sh
uv run python scripts/preview.py
```

Starts <http://localhost:8000> with made-up contacts and a test identity provider that lets everyone in. It can only be reached from this computer. `--samples` adds missing sample people. `--lang de` switches the preview to German, `--lang en` to English.

### Languages

Everyone who signs in has an account of their own, and nobody sees anything of the others. Every account has its own language. The default is English, and you switch it on the page "Settings". The English texts are in the code and in the templates as `t("…")` or `q("…")`, every other language is a file in `src/peoplebase/locales`.

To add a language, copy `de.json`, for example to `fr.json`, and translate the right-hand sides. The entry `English` says what the language calls itself. That is all, the switch then offers it. `uv run pytest tests/test_i18n.py` reports missing and unused texts and wrong placeholders.

Everything else in the repository is in English. `tests/test_english_only.py` checks that and lists the exceptions.

## License

Copyright (C) 2026 Peoplebase contributors. Peoplebase is free software under the [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0-only): you may use, change and share it, and everything you pass on, or offer to others over a network, has to stay under the same licence with its source available. If you run a changed version, point `SOURCE_URL` in `src/peoplebase/about.py` at its source; the page "About and licences" links there.

The packages it uses and their licences are listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) (`uv run python scripts/notices.py` updates it). The font Inter comes with its own licence in [`OFL.txt`](src/peoplebase/static/fonts/OFL.txt). To report a security problem, see [SECURITY.md](SECURITY.md).
