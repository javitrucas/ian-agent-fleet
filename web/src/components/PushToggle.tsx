import React, { useCallback, useEffect, useState } from "react";
import { Bell, BellOff, Loader2, Send } from "lucide-react";
import { SectionLabel } from "./ui/kit";

type PushState = "loading" | "unsupported" | "needs-install" | "denied" | "off" | "on";

function urlBase64ToUint8Array(base64: string): Uint8Array<ArrayBuffer> {
  const padded = (base64 + "=".repeat((4 - (base64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(padded);
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
  return out;
}

function isIos(): boolean {
  return /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}

function isStandalone(): boolean {
  return (
    window.matchMedia("(display-mode: standalone)").matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  );
}

async function postJson(url: string, body: unknown): Promise<Response> {
  return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

/** "Notificaciones en este dispositivo": Web Push for the installed app (iPhone home-screen shortcut). */
export const PushToggle: React.FC = () => {
  const [state, setState] = useState<PushState>("loading");
  const [publicKey, setPublicKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const refresh = useCallback(async () => {
    const supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
    if (!supported) {
      setState(isIos() && !isStandalone() ? "needs-install" : "unsupported");
      return;
    }
    if (Notification.permission === "denied") {
      setState("denied");
      return;
    }
    try {
      const keyRes = await fetch("/api/push/public-key");
      if (keyRes.ok) setPublicKey(((await keyRes.json()) as { public_key: string }).public_key);
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription();
      if (!sub) {
        setState("off");
        return;
      }
      const res = await postJson("/api/push/status", { endpoint: sub.endpoint });
      const data = res.ok ? ((await res.json()) as { subscribed: boolean }) : { subscribed: false };
      setState(data.subscribed ? "on" : "off");
    } catch {
      setState("off");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const enable = async () => {
    setBusy(true);
    setMessage("");
    try {
      // iOS only allows the permission prompt straight from the tap: ask before any other await.
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        setState(permission === "denied" ? "denied" : "off");
        return;
      }
      let key = publicKey;
      if (!key) {
        const keyRes = await fetch("/api/push/public-key");
        key = ((await keyRes.json()) as { public_key: string }).public_key;
      }
      const reg = await navigator.serviceWorker.ready;
      const existing = await reg.pushManager.getSubscription();
      const sub =
        existing ??
        (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(key) }));
      const res = await postJson("/api/push/subscribe", sub.toJSON());
      if (!res.ok) throw new Error("subscribe");
      setState("on");
      const test = await postJson("/api/push/test", {});
      setMessage(test.ok ? "Listo. Te he mandado una notificación de prueba." : "Activadas, pero la prueba no llegó a enviarse.");
    } catch {
      setMessage("No se pudieron activar. Inténtalo de nuevo.");
    } finally {
      setBusy(false);
    }
  };

  const disable = async () => {
    setBusy(true);
    setMessage("");
    try {
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription();
      if (sub) {
        await postJson("/api/push/unsubscribe", { endpoint: sub.endpoint });
        await sub.unsubscribe();
      }
      setState("off");
    } finally {
      setBusy(false);
    }
  };

  const sendTest = async () => {
    setBusy(true);
    setMessage("");
    try {
      const res = await postJson("/api/push/test", {});
      setMessage(res.ok ? "Enviada. Debería llegarte en unos segundos." : "No se pudo enviar la prueba.");
    } finally {
      setBusy(false);
    }
  };

  const hint: Record<PushState, string> = {
    loading: "Comprobando…",
    unsupported: "Este navegador no admite notificaciones push.",
    "needs-install":
      "En el iPhone, primero añade Ian a la pantalla de inicio (Compartir → «Añadir a pantalla de inicio») y ábrela desde el icono.",
    denied: "Las notificaciones están bloqueadas para Ian. En el iPhone: Ajustes → Notificaciones → Ian; en el ordenador, en los permisos del sitio.",
    off: "Recibe recordatorios, agenda y avisos de Ian en este dispositivo, aunque la app esté cerrada.",
    on: "Activadas en este dispositivo. Los avisos de Ian te llegarán aquí.",
  };

  const btn =
    "pressable px-3 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 disabled:opacity-50";

  return (
    <section className="space-y-3">
      <div className="space-y-1">
        <h3>
          <SectionLabel icon={Bell}>Notificaciones</SectionLabel>
        </h3>
        <p className="text-xs text-fg-2 leading-relaxed">{hint[state]}</p>
      </div>
      {(state === "off" || state === "on") && (
        <div className="flex flex-wrap gap-2">
          {state === "off" ? (
            <button type="button" onClick={enable} disabled={busy} className={`${btn} border border-accent/40 bg-accent/15 text-fg hover:bg-accent/25 min-h-[40px]`}>
              {busy ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <Bell className="w-4 h-4" aria-hidden="true" />}
              Activar notificaciones
            </button>
          ) : (
            <>
              <button type="button" onClick={sendTest} disabled={busy} className={`${btn} border border-line bg-surface text-fg min-h-[40px]`}>
                {busy ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <Send className="w-4 h-4" aria-hidden="true" />}
                Enviar prueba
              </button>
              <button type="button" onClick={disable} disabled={busy} className={`${btn} border border-line text-fg-2 hover:text-fg min-h-[40px]`}>
                <BellOff className="w-4 h-4" aria-hidden="true" /> Desactivar
              </button>
            </>
          )}
        </div>
      )}
      {message && <p className="text-xs text-ink-amber" role="status">{message}</p>}
    </section>
  );
};
