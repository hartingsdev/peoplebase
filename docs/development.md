# Development

How to run and test Peoplebase from the source. How we work together is in [CONTRIBUTING.md](../CONTRIBUTING.md), the layers of the code in [AGENTS.md](../AGENTS.md#where-things-are).

## Tests

```sh
uv sync
uv run playwright install chromium   # once, for the tests in the browser
uv run pytest tests/test_merging.py   # the tests a change needs, GitHub runs all of them
uv run ruff check . && uv run ruff format --check .
```

The tests start the whole app including an identity provider on this computer and use only made-up contacts. `uv run pytest` runs all of them, which takes a while because most drive a real browser.

`uv run pytest -n 4` runs them on four cores at the same time. GitHub spreads them over five machines with four cores each, by how long each test took: `tests/durations.json`. A test missing there counts as a quick one, so new tests need no entry. When slow tests were added or got faster, `uv run pytest -n 4 --store-durations` writes the file again.

## Preview

```sh
uv run python scripts/preview.py
```

Starts <http://localhost:8000> with made-up contacts and a test identity provider that lets everyone in. It can only be reached from this computer. `--samples` adds missing sample people. `--lang de` switches the preview to German, `--lang en` to English.

## Languages

Everyone who signs in has an account of their own, and nobody sees anything of the others. Every account has its own language. The default is English, and you switch it on the page "Settings". The English texts are in the code and in the templates as `t("…")` or `q("…")`, every other language is a file in `src/peoplebase/locales`.

To add a language, copy `de.json`, for example to `fr.json`, and translate the right-hand sides. The entry `English` says what the language calls itself. That is all, the switch then offers it. `uv run pytest tests/test_i18n.py` reports missing and unused texts and wrong placeholders.

Everything else in the repository is in English. `tests/test_english_only.py` checks that and lists the exceptions.

## Building the image yourself

Releases come with a ready image on `ghcr.io` (see the [README](../README.md#run-it-yourself)). To run a version of your own, build it from the source:

```sh
git clone https://github.com/hartingsdev/peoplebase.git
docker build -t peoplebase peoplebase
```

Then start it like in the README, with `peoplebase` instead of `ghcr.io/hartingsdev/peoplebase:<version>`. The repository uses Git's SHA-256 object format, so an old Git can't clone it. If you offer a changed version to others, point `SOURCE_URL` in `src/peoplebase/about.py` at its source (AGPL-3.0).
