FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    TZ=Europe/Vienna \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN useradd --create-home --uid 1000 heinz
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --no-cache --compile-bytecode && \
    apt-get update && apt-get install -y --no-install-recommends libatomic1 && \
    playwright install --with-deps firefox && \
    rm -rf /var/lib/apt/lists/*

COPY . .
RUN mkdir -p log state && chown heinz:heinz log state

USER heinz
CMD ["python", "heinz_bot.py"]
