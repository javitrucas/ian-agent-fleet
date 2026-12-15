

/** Spanish labels for workshop task states (shared by the Taller and the Vida page). */
export const STATUS_LABEL: Record<string, string> = {
  queued: "En cola",
  preparing: "Preparando",
  coding: "Programando",
  testing: "Ejecutando tests",
  fixing: "Corrigiendo fallos",
  committing: "Guardando cambios",
  pushing: "Subiendo la rama",
  pr_open: "PR abierta",
  ci_running: "Esperando comprobaciones",
  ready: "Lista para revisar",
  ci_failed: "Comprobaciones fallidas",
  tests_failed: "Tests fallidos",
  needs_input: "Necesita tu respuesta",
  error: "Error",
  cancelled: "Cancelada",
  merged: "Fusionada",
  discarded: "Descartada",
};

export function statusLabel(task: { status: string; status_label?: string | null }): string {
  const raw = STATUS_LABEL[task.status] || task.status_label || task.status || "—";
  return raw.charAt(0).toUpperCase() + raw.slice(1);
}
