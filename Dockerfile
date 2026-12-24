FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    TZ=Europe/Vienna

RUN useradd --create-home --uid 1000 heinz
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --no-cache --compile-bytecode

COPY . .
RUN mkdir -p log state && chown heinz:heinz log state

USER heinz
CMD ["python", "heinz_bot.py"]
