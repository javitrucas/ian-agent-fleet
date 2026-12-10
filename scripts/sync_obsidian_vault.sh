#!/usr/bin/env bash
# Auto-sync Obsidian vault (/opt/ian-agent-fleet/vault_demo) with a private GitHub repository.
# Intended to run on the VPS host (cron / systemd timer) using the host's ~/.ssh/id_ed25519 key.

set -euo pipefail

VAULT_DIR="${1:-/opt/ian-agent-fleet/vault_demo}"
BRANCH="${VAULT_BRANCH:-main}"

if [ ! -d "$VAULT_DIR/.git" ]; then
  echo "[vault-sync] No existe repo Git en $VAULT_DIR; omitiendo."
  exit 0
fi

cd "$VAULT_DIR"

if ! git remote get-url origin >/dev/null 2>&1; then
  echo "[vault-sync] Sin remoto 'origin' configurado en $VAULT_DIR."
  echo "[vault-sync] Configúralo con: git -C $VAULT_DIR remote add origin git@github.com:javitrucas/<tu-vault>.git"
  exit 0
fi

git config user.name "${GIT_USER_NAME:-Agente Obsidian}"
git config user.email "${GIT_USER_EMAIL:-agente@local.demo}"

git add -A
if ! git diff --cached --quiet; then
  git commit -m "chore(vault): auto sync $(date -u +%Y-%m-%dT%H:%M:%SZ)"
fi

if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
  git pull --rebase --autostash origin "$BRANCH"
fi

git push -u origin "$BRANCH"
