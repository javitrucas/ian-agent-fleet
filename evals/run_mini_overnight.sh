#!/bin/bash
# eval-v1-mini (noche del 14→15/12/2026): 24 casos × 2 repeticiones sin dejar a Ian sin cuota.
# La cuota diaria de Gemini (clave compartida con producción) se reinicia a las 08:00 UTC.
#   Fase A (hoy):     hasta BUDGET_TONIGHT llamadas (deja margen para el briefing de las 07:30 UTC).
#   Espera:           hasta las 08:05 UTC.
#   Fase B (mañana):  hasta BUDGET_MORNING llamadas más.
#   Después:          juez ciego (si responde), hoja humana e informe.
set -u
cd "$(dirname "$0")/.."
PY=.venv/bin/python
OUTDIR=evals/results/compare-v1-mini
SUB=(--out "$OUTDIR" --ids-file evals/cases/mini_ids.txt)
LOG="$OUTDIR/overnight.log"
mkdir -p "$OUTDIR"
log() { echo "== $(date -u '+%Y-%m-%d %H:%M:%S UTC') $*" >> "$LOG"; }
cf() { "$PY" evals/compare_fleets.py "$@" "${SUB[@]}" >> "$LOG" 2>&1; }

log "fase A (tope ${BUDGET_TONIGHT:-150} llamadas)"
cf run --reps 1 2 --max-calls "${BUDGET_TONIGHT:-150}"; rc=$?
log "fase A terminó con código $rc"
if [ "$rc" != 0 ]; then
  if [ "$(date -u +%H)" -lt 8 ]; then day=$(date -u +%Y-%m-%d); else day=$(date -u -v+1d +%Y-%m-%d); fi
  target=$(date -u -j -f "%Y-%m-%d %H:%M:%S" "$day 08:05:00" +%s)
  log "espero al reinicio de cuota: $day 08:05 UTC"
  while [ "$(date -u +%s)" -lt "$target" ]; do sleep 60; done
  log "fase B (tope ${BUDGET_MORNING:-320} llamadas)"
  cf run --reps 1 2 --max-calls "${BUDGET_MORNING:-320}"; rc=$?
  log "fase B terminó con código $rc"
fi
log "juez"
cf judge --reps 1 2; log "juez terminó con código $?"
cf human-sheet --n 25
cf report --reps 1 2
log "FIN"
