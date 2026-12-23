# syntax=docker/dockerfile:1.7
# ---- web stage: build the React SPA into app/static/dist ------------------------------
FROM node:20-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

# ---- build stage: compile wheels once ------------------------------------------------
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
COPY pyproject.toml ./
RUN python -m venv /venv && /venv/bin/pip install --upgrade pip \
 && /venv/bin/pip install "fastapi>=0.115" "uvicorn[standard]>=0.30" "sqlalchemy[asyncio]>=2.0.30" "asyncpg>=0.29" \
      "alembic>=1.13" "redis>=5.0" "pydantic>=2.7" "pydantic-settings>=2.3" "prometheus-client>=0.20"

# ---- runtime stage: small, non-root ---------------------------------------------------
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/venv/bin:$PATH"
RUN useradd --create-home --uid 10001 slotguard
COPY --from=build /venv /venv
WORKDIR /app
COPY --chown=slotguard:slotguard app ./app
COPY --chown=slotguard:slotguard --from=web /src/app/static/dist ./app/static/dist
COPY --chown=slotguard:slotguard bench/results ./bench/results
COPY --chown=slotguard:slotguard migrations ./migrations
COPY --chown=slotguard:slotguard alembic.ini ./
USER slotguard
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:' + __import__('os').environ.get('PORT','8000') + '/healthz', timeout=2).status == 200 else 1)"
# Migrate, then serve. --workers is set from the env so the same image fits any box.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-2} --proxy-headers --forwarded-allow-ips='*'"]
