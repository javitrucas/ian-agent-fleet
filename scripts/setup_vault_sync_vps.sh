#!/usr/bin/env bash
# Configure private GitHub remote for /opt/ian-agent-fleet/vault_demo and install a 2-minute sync cron.
# Usage: ./scripts/setup_vault_sync_vps.sh git@github.com:javitrucas/<your-private-vault>.git

set -euo pipefail

REPO_URL="${1:-}"
VAULT_DIR="${2:-/opt/ian-agent-fleet/vault_demo}"
SYNC_SCRIPT="/opt/ian-agent-fleet/scripts/sync_obsidian_vault.sh"

if [ -z "$REPO_URL" ]; then
  echo "Uso: $0 <git@github.com:usuario/repo-vault.git> [ruta_vault]"
  exit 1
fi

chmod +x "$SYNC_SCRIPT"
git -C "$VAULT_DIR" branch -M main || true

if git -C "$VAULT_DIR" remote get-url origin >/dev/null 2>&1; then
  git -C "$VAULT_DIR" remote set-url origin "$REPO_URL"
else
  git -C "$VAULT_DIR" remote add origin "$REPO_URL"
fi

"$SYNC_SCRIPT" "$VAULT_DIR"

CRON_LINE="*/2 * * * * $SYNC_SCRIPT $VAULT_DIR >> /var/log/ian-vault-sync.log 2>&1"
(crontab -l 2>/dev/null | grep -v "sync_obsidian_vault.sh" || true; echo "$CRON_LINE") | crontab -
echo "[setup-vault-sync] Remoto configurado y cron cada 2 minutos instalado."
