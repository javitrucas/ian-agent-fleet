/**
 * Ubicación del dispositivo para preguntas tipo "¿dónde estoy?" / "cerca de mí".
 * Solo se pide cuando el mensaje habla de ubicación: el navegador muestra su propio aviso de
 * permiso la primera vez y, si el usuario lo deniega o tarda, seguimos sin ubicación.
 */
const LOCATION_INTENT_RE =
  /ubicaci[oó]n|localizaci[oó]n|d[oó]nde\s+estoy|d[oó]nde\s+me\s+encuentro|cerca\s+de\s+m[ií]|cerca\s+de\s+aqu[ií]|aqu[ií]\s+cerca|por\s+aqu[ií]|desde\s+aqu[ií]|mi\s+zona|mi\s+posici[oó]n/i;

export interface ClientLocationPayload {
  latitude: number;
  longitude: number;
  accuracy_m: number | null;
}

export function mentionsLocation(text: string): boolean {
  return LOCATION_INTENT_RE.test(text || "");
}

export function getClientLocation(timeoutMs = 6000): Promise<ClientLocationPayload | null> {
  if (typeof navigator === "undefined" || !navigator.geolocation) return Promise.resolve(null);
  return new Promise((resolve) => {
    let settled = false;
    const done = (v: ClientLocationPayload | null) => {
      if (settled) return;
      settled = true;
      resolve(v);
    };
    const timer = window.setTimeout(() => done(null), timeoutMs + 500);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        window.clearTimeout(timer);
        done({
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          accuracy_m: Number.isFinite(pos.coords.accuracy) ? Math.round(pos.coords.accuracy) : null,
        });
      },
      () => {
        window.clearTimeout(timer);
        done(null);
      },
      { enableHighAccuracy: false, timeout: timeoutMs, maximumAge: 5 * 60 * 1000 },
    );
  });
}
