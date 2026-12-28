FROM node:24-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY templates/ ../templates/
RUN npm run build

FROM python:3.13-slim AS dependencies
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.14.0 && uv sync --locked --no-dev

FROM python:3.13-slim AS runtime
ARG APP_UID=10001
ARG APP_GID=10001
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/opt/venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings.prod
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/*
COPY --from=dependencies /opt/venv /opt/venv
COPY --chown=${APP_UID}:${APP_GID} manage.py ./
COPY --chown=${APP_UID}:${APP_GID} config/ config/
COPY --chown=${APP_UID}:${APP_GID} apps/ apps/
COPY --chown=${APP_UID}:${APP_GID} templates/ templates/
COPY --from=frontend --chown=${APP_UID}:${APP_GID} /build/static_build static_build/
RUN groupadd --gid "$APP_GID" exotic && useradd --uid "$APP_UID" --gid "$APP_GID" --no-create-home exotic \
    && mkdir staticfiles backups && chmod 700 backups && chown exotic:exotic staticfiles backups
USER ${APP_UID}:${APP_GID}
EXPOSE 8000
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "--proxy-headers", "--no-server-name", "config.asgi:application"]
