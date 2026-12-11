FROM node:22-slim AS web-builder

WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates ffmpeg libcairo2 \
    && rm -rf /var/lib/apt/lists/*

# Configuración global de Git para respaldos automáticos del vault de Obsidian
RUN git config --global user.name "Agente Obsidian" \
    && git config --global user.email "agente@local.demo" \
    && git config --global init.defaultBranch main \
    && git config --global --add safe.directory /app/vault_demo \
    && git config --global --add safe.directory /app/repo

WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# Elias (Navegante): Chromium *headless shell* only (no full Chrome/UI) + its system libs.
# Launched on demand by src/tools/browser.py and closed when idle (BROWSER_IDLE_TIMEOUT_SEC).
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN python -m playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/* /tmp/* /root/.cache

# Natalia (Analista de datos): caché de fuentes de matplotlib precalculada, legible por el worker sin privilegios.
ENV ANALYSIS_MPL_CACHE=/opt/mplcache
RUN mkdir -p /opt/mplcache \
    && MPLCONFIGDIR=/opt/mplcache python -c "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; import seaborn" \
    && chmod -R a+rX /opt/mplcache

COPY src/ ./src/
COPY tests/ ./tests/
COPY --from=web-builder /web/dist ./web/dist
COPY README.md requirements.txt requirements-dev.txt docker-compose.yml Dockerfile ./

RUN mkdir -p /app/vault_demo /app/data /app/credentials

# Liveness for `docker compose ps`, autoheal and the deploy script. /api/health is token-exempt.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import os,sys,urllib.request; sys.exit(0) if os.getenv('WEB_ENABLED','true').lower() in ('false','0','no','off') else urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.getenv('WEB_PORT','8000'), timeout=4)" || exit 1

CMD ["python", "-m", "src.main"]
