#!/bin/bash
# eval-v1-mini (noche del 14→15/12/2026): 24 casos × 2 repeticiones sin dejar a Ian sin cuota.
# La cuota diaria de Gemini (clave compartida con producción) se reinicia a las 08:00 UTC.
#   Fase A (hoy):     hasta BUDGET_TONIGHT llamadas (deja margen para el briefing de las 07:30 UTC).
#   Espera:           hasta las 08:05 UTC.
#   Fase B (mañana):  hasta BUDGET_MORNING llamadas más.
#   Después:          juez ciego (si responde), hoja humana e informe.
set -u
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
OUTDIR=evals/results/compare-v1-mini
SUB=(--out "$OUTDIR" --ids-file evals/cases/mini_ids.txt)
LOG="$OUTDIR/overnight.log"
mkdir -p "$OUTDIR"
log() { echo "== $(date -u '+%Y-%m-%d %H:%M:%S UTC') $*" >> "$LOG"; }
cf() { "$PY" evals/compare_fleets.py "$@" "${SUB[@]}" >> "$LOG" 2>&1; }
REPOS=()  # en el VPS los checkouts congelados no están en /tmp
[ -n "${OLD_REPO:-}" ] && REPOS+=(--old-repo "$OLD_REPO")
[ -n "${NEW_REPO:-}" ] && REPOS+=(--new-repo "$NEW_REPO")

log "fase A (tope ${BUDGET_TONIGHT:-150} llamadas)"
cf run --reps 1 2 --max-calls "${BUDGET_TONIGHT:-150}" "${REPOS[@]}"; rc=$?
log "fase A terminó con código $rc"
if [ "$rc" != 0 ]; then
  # próximo 08:05 UTC (portable macOS/Linux)
  target=$("$PY" -c "import datetime as d; n=d.datetime.now(d.timezone.utc); t=n.replace(hour=8,minute=5,second=0,microsecond=0); t=t if t>n else t+d.timedelta(days=1); print(int(t.timestamp()))")
  log "espero al reinicio de cuota: $(date -u -d @"$target" 2>/dev/null || date -u -r "$target") "
  while [ "$(date -u +%s)" -lt "$target" ]; do sleep 60; done
  log "fase B (tope ${BUDGET_MORNING:-320} llamadas)"
  cf run --reps 1 2 --max-calls "${BUDGET_MORNING:-320}" "${REPOS[@]}"; rc=$?
  log "fase B terminó con código $rc"
fi
log "juez"
cf judge --reps 1 2; log "juez terminó con código $?"
cf human-sheet --n 25
cf report --reps 1 2
log "FIN"
