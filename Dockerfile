FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_NO_DEV=1 PATH=/app/.venv/bin:$PATH DATA_DIR=/data TZ=Europe/Berlin
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-install-project
COPY src src
RUN uv sync --locked --no-editable && useradd --uid 10001 --no-create-home peoplebase && install -d -o peoplebase -m 700 /data
USER peoplebase
VOLUME /data
EXPOSE 8000
HEALTHCHECK CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]
CMD ["peoplebase", "serve", "--host", "0.0.0.0"]
