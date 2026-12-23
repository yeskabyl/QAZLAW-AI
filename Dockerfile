# syntax=docker/dockerfile:1

# The web page: files that the API serves. Nothing of Node.js gets into the image.
FROM node:24-slim AS page
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts --no-audit --no-fund
COPY web ./
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.24 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev

FROM python:3.12-slim
# New volumes take over the owner of these folders, so the unprivileged user can write to them.
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && install -d -o app -g app /run/qazlaw /run/reader /data/documents /models
WORKDIR /srv
COPY --from=build /srv/.venv .venv
COPY --from=page /web/out ./web
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY backend/app ./app
ENV PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 QAZLAW_WEB_DIR=/srv/web
USER app
CMD ["python", "-m", "app.main"]
