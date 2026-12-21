FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.12-slim-trixie AS base
WORKDIR /app

# Exactly the packages from uv.lock, then the app itself as a wheel. Compiled now, because the app can't write
# to its own folder later. uv and the sources stay behind in this stage.
FROM base AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_NO_DEV=1 UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock LICENSE ./
RUN uv sync --locked --no-install-project
COPY src src
# Everyone could write to the lock that uv leaves behind.
RUN uv sync --locked --no-editable && rm .venv/.lock

FROM base
# The app belongs to root. Only /data can be written to, a named volume takes over its owner.
RUN groupadd --gid 10001 peoplebase \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin peoplebase \
 && install -d -o peoplebase -g peoplebase -m 700 /data
COPY --from=build /app/.venv .venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 DATA_DIR=/data TZ=Europe/Berlin
USER peoplebase
VOLUME /data
EXPOSE 8000

# Set by the workflows in .github/workflows: the version of a release, otherwise date and commit. This far down,
# so that a new number does not throw away the steps above from the build cache.
ARG APP_VERSION=development
ENV APP_VERSION=$APP_VERSION
LABEL org.opencontainers.image.version=$APP_VERSION

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --start-interval=1s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]
CMD ["peoplebase", "serve", "--host", "0.0.0.0"]
