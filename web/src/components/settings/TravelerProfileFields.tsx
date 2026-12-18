import React from "react";
import { Plane, ShieldCheck } from "lucide-react";
import type { TravelerProfile } from "../../types/browser";
import { SectionLabel } from "../ui/kit";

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

const INPUT =
  "drw-field w-full min-h-[40px] rounded-xl bg-well border border-line px-3 py-2 text-[13px] text-fg placeholder:text-fg-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 disabled:opacity-60";

interface Props {
  profile: TravelerProfile;
  loading: boolean;
  error?: string | null;
  onChange: (key: keyof TravelerProfile, value: string) => void;
}

/**
 * Elias's traveler profile (data he may use to fill booking forms), as plain fields: the settings
 * drawer owns loading and saving, so it is saved with the same «Guardar» as everything else.
 * Payment and identity-document data are never stored (the backend rejects them).
 */
export const TravelerProfileFields: React.FC<Props> = ({ profile, loading, error, onChange }) => (
  <section className="space-y-3" aria-label="Perfil de viajero de Elias">
    <div className="space-y-1">
      <SectionLabel icon={Plane}>Perfil de viajero (Elias)</SectionLabel>
      <p className="text-xs text-fg-2 leading-relaxed">
        Elias usa estos datos para rellenar reservas y compras hasta el paso de pago. El pago lo haces tú.
      </p>
    </div>

    <div data-kind="ok" className="drw-note flex items-start gap-2 rounded-xl border border-emerald-400/20 bg-emerald-500/[0.06] px-3 py-2 text-xs text-ink-emerald">
      <ShieldCheck className="w-3.5 h-3.5 mt-0.5 shrink-0" aria-hidden="true" />
      <span>Nunca se guardan datos de pago (tarjetas, IBAN) ni documentos de identidad (DNI, NIE, pasaporte).</span>
    </div>

    <div className="grid grid-cols-1 min-[430px]:grid-cols-2 gap-2.5">
      {FIELDS.map((f) => (
        <label key={f.key} className="space-y-1 text-xs text-fg-2">
          <span>{f.label}</span>
          <input
            type={f.type || "text"}
            value={profile[f.key]}
            placeholder={f.placeholder}
            autoComplete={f.autoComplete || "off"}
            maxLength={f.maxLength}
            disabled={loading}
            onChange={(e) =>
              onChange(f.key, f.key === "home_airport" || f.key === "preferred_currency" ? e.target.value.toUpperCase() : e.target.value)
            }
            className={INPUT}
          />
        </label>
      ))}
    </div>

    <label className="block space-y-1 text-xs text-fg-2">
      <span>Notas (ventanilla, equipaje, cadenas hoteleras…)</span>
      <textarea
        value={profile.notes}
        rows={2}
        maxLength={600}
        disabled={loading}
        placeholder="Prefiero ventanilla y vuelos directos; hoteles con cancelación gratuita."
        onChange={(e) => onChange("notes", e.target.value)}
        className={`${INPUT} resize-y`}
      />
    </label>

    {error && (
      <p role="alert" className="text-xs text-ink-rose">
        {error}
      </p>
    )}
  </section>
);

export default TravelerProfileFields;
