/** Llamadas a la API de «Sistema»: JSON in, JSON out, errores con el `detail` del servidor. */

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function parse<T>(res: Response): Promise<T> {
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = data && typeof data === "object" && "detail" in data ? (data as { detail: unknown }).detail : null;
    const text = typeof detail === "string" ? detail : res.status === 503 ? "Este servicio no está disponible en el servidor." : `Error ${res.status}`;
    throw new ApiError(text, res.status);
  }
  return data as T;
}

export async function apiGet<T>(url: string, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, { signal, headers: { Accept: "application/json" } });
  } catch (err) {
    if ((err as { name?: string }).name === "AbortError") throw err;
    throw new ApiError("No se pudo conectar con Ian.", 0);
  }
  return parse<T>(res);
}

export async function apiSend<T = unknown>(method: "POST" | "DELETE", url: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("No se pudo conectar con Ian.", 0);
  }
  return parse<T>(res);
}

export function errorText(err: unknown): string {
  return err instanceof Error ? err.message : "Algo ha fallado.";
}
