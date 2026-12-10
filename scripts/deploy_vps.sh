#!/usr/bin/env bash
# Zero-clutter VPS deployment script executed by GitHub Actions after CI passes on `main`.
# Usage: bash /opt/ian-agent-fleet/scripts/deploy_vps.sh

set -euo pipefail

APP_DIR="${APP_DIR:-/opt/ian-agent-fleet}"
BRANCH="${DEPLOY_BRANCH:-main}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/api/health}"

cd "$APP_DIR"

echo "[deploy] 1/4 Sincronizando rama '$BRANCH' en $APP_DIR..."
git config core.fileMode false
git fetch origin "$BRANCH"
git checkout "$BRANCH"
git pull --ff-only origin "$BRANCH"

chmod +x scripts/*.sh 2>/dev/null || true

echo "[deploy] 2/4 Reconstruyendo y recreando contenedor Docker..."
docker compose up -d --build --force-recreate --remove-orphans

echo "[deploy] 3/4 Esperando healthcheck en $HEALTH_URL..."
HEALTH_OK=0
for i in $(seq 1 25); do
  if resp="$(curl -fsS --max-time 3 "$HEALTH_URL" 2>/dev/null)"; then
    echo "[deploy] Healthcheck OK (intento $i): $resp"
    HEALTH_OK=1
    break
  fi
  sleep 2
done

if [ "$HEALTH_OK" -ne 1 ]; then
  echo "[deploy] ERROR: el servicio no respondió a tiempo en $HEALTH_URL"
  docker compose logs --tail=60
  exit 1
fi

echo "[deploy] 4/4 Limpiando imágenes Docker huérfanas..."
docker image prune -f >/dev/null 2>&1 || true

echo "[deploy] Despliegue completado con éxito ($(git rev-parse --short HEAD))."
