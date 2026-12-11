import React, { useCallback, useEffect, useState } from "react";
import { Check, Plane, RefreshCw, ShieldCheck } from "lucide-react";
import {
  EMPTY_TRAVELER_PROFILE,
  type TravelerProfile,
  type TravelerProfileResponse,
} from "../types/browser";

interface TravelerProfileCardProps {
  authToken?: string;
}

type FieldDef = {
  key: keyof TravelerProfile;
  label: string;
  placeholder: string;
  type?: string;
  autoComplete?: string;
  maxLength?: number;
};

const FIELDS: FieldDef[] = [
  { key: "first_name", label: "Nombre", placeholder: "Ana", autoComplete: "given-name" },
  { key: "last_name", label: "Apellidos", placeholder: "García López", autoComplete: "family-name" },
  { key: "email", label: "Email", placeholder: "ana@ejemplo.com", type: "email", autoComplete: "email" },
  { key: "phone", label: "Teléfono", placeholder: "+34 600 000 000", type: "tel", autoComplete: "tel" },
  { key: "birth_date", label: "Fecha de nacimiento", placeholder: "AAAA-MM-DD", type: "date", autoComplete: "bday" },
  { key: "nationality", label: "Nacionalidad", placeholder: "Española" },
  { key: "home_airport", label: "Aeropuerto base", placeholder: "MAD", maxLength: 4 },
  { key: "preferred_currency", label: "Moneda", placeholder: "EUR", maxLength: 3 },
];

const INPUT_CLASS =
  "w-full rounded-lg bg-white/5 border border-white/15 px-2.5 py-1.5 text-[11px] text-slate-100 placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75";

/**
 * Settings card to edit Elias's traveler profile (data he may use to fill booking forms).
 * Payment and identity-document data are never stored (the backend rejects them).
 */
export function TravelerProfileCard({ authToken }: TravelerProfileCardProps) {
  const [profile, setProfile] = useState<TravelerProfile>(EMPTY_TRAVELER_PROFILE);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const api = useCallback(
    async <T,>(path: string, init?: RequestInit): Promise<T> => {
      const headers = new Headers(init?.headers);
      if (init?.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
      if (authToken) headers.set("Authorization", `Bearer ${authToken}`);
      const res = await fetch(path, { ...init, headers });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = (data as { detail?: unknown })?.detail;
        throw new Error(typeof detail === "string" ? detail : `Error ${res.status}`);
      }
      return data as T;
    },
    [authToken],
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api<TravelerProfileResponse>("/api/browser/profile");
      setProfile({ ...EMPTY_TRAVELER_PROFILE, ...(data.profile || {}) });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  const update = (key: keyof TravelerProfile, value: string) => {
    setSaved(false);
    setProfile((prev) => ({ ...prev, [key]: value }));
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const data = await api<TravelerProfileResponse>("/api/browser/profile", {
        method: "PUT",
        body: JSON.stringify(profile),
      });
      setProfile({ ...EMPTY_TRAVELER_PROFILE, ...(data.profile || {}) });
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="pt-5 border-t border-white/10 space-y-3" aria-labelledby="traveler-profile-title">
      <div className="flex items-center justify-between gap-2">
        <h3
          id="traveler-profile-title"
          className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300"
        >
          <Plane className="w-3.5 h-3.5 text-amber-300" aria-hidden="true" />
          <span>Perfil de viajero (Elias)</span>
        </h3>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          aria-label="Recargar perfil de viajero"
          className="pressable p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
        </button>
      </div>

      <p className="text-[11px] text-slate-400 leading-relaxed">
        Elias usa estos datos para rellenar reservas y compras hasta el paso de pago. El pago lo haces tú.
      </p>

      <div className="flex items-start gap-2 rounded-lg border border-emerald-400/20 bg-emerald-500/[0.06] px-2.5 py-2 text-[11px] text-emerald-200">
        <ShieldCheck className="w-3.5 h-3.5 mt-0.5 shrink-0" aria-hidden="true" />
        <span>
          Nunca se guardan datos de pago (tarjetas, IBAN) ni documentos de identidad (DNI, NIE, pasaporte). Esos los
          introduces tú en el último paso.
        </span>
      </div>

      <div className="grid grid-cols-2 gap-2">
        {FIELDS.map((f) => (
          <label key={f.key} className="space-y-1 text-[11px] text-slate-300">
            <span>{f.label}</span>
            <input
              type={f.type || "text"}
              value={profile[f.key]}
              placeholder={f.placeholder}
              autoComplete={f.autoComplete || "off"}
              maxLength={f.maxLength}
              disabled={loading}
              onChange={(e) =>
                update(
                  f.key,
                  f.key === "home_airport" || f.key === "preferred_currency"
                    ? e.target.value.toUpperCase()
                    : e.target.value,
                )
              }
              className={INPUT_CLASS}
            />
          </label>
        ))}
      </div>

      <label className="block space-y-1 text-[11px] text-slate-300">
        <span>Notas (preferencias: ventanilla, equipaje, cadenas hoteleras…)</span>
        <textarea
          value={profile.notes}
          rows={2}
          maxLength={600}
          disabled={loading}
          placeholder="Prefiero ventanilla y vuelos directos; hoteles con cancelación gratuita."
          onChange={(e) => update("notes", e.target.value)}
          className={`${INPUT_CLASS} resize-y`}
        />
      </label>

      {error && (
        <div role="alert" className="text-[11px] text-rose-300">
          {error}
        </div>
      )}

      <div className="flex items-center justify-end gap-2">
        {saved && !error && (
          <span className="flex items-center gap-1 text-[11px] text-emerald-300" role="status">
            <Check className="w-3.5 h-3.5" aria-hidden="true" /> Guardado
          </span>
        )}
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || loading}
          className="pressable py-1.5 px-3 rounded-full text-xs font-medium bg-amber-500/15 text-amber-200 border border-amber-400/30 hover:bg-amber-500/25 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
        >
          {saving ? "Guardando…" : "Guardar perfil"}
        </button>
      </div>
    </section>
  );
}

export default TravelerProfileCard;
