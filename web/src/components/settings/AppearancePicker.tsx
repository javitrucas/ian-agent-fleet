import React, { useRef } from "react";
import { Check } from "lucide-react";
import type { DesignId, ThemeId } from "../../types";
import { DESIGNS, designMeta, hexAlpha, themeMeta, themesOf, type ThemeMeta } from "../../utils/design";

/**
 * Selector de apariencia: tres tarjetas de DISEÑO con una miniatura fiel (formas, material y
 * disposición propios de cada uno) y, debajo, los TEMAS del diseño elegido como muestras.
 * Las miniaturas se dibujan con los colores del catálogo (no con los tokens activos), así que
 * enseñan cómo quedaría cada diseño sin cambiarlo.
 */

interface AppearancePickerProps {
  design: DesignId;
  theme: ThemeId;
  onChange: (design: DesignId, theme: ThemeId) => void;
  /** Tema que se aplicaría al cambiar a otro diseño (conserva claro/oscuro si puede). */
  themeForDesign: (design: DesignId) => ThemeId;
}

/** Roving tabindex + flechas, como un radiogroup nativo. */
function useRadioArrows() {
  const ref = useRef<HTMLDivElement | null>(null);
  const onKeyDown = (e: React.KeyboardEvent) => {
    const keys = ["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"];
    if (!keys.includes(e.key)) return;
    const items = Array.from(ref.current?.querySelectorAll<HTMLButtonElement>('[role="radio"]') ?? []);
    if (!items.length) return;
    const i = items.findIndex((el) => el === document.activeElement);
    const dir = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
    const next = items[(i + dir + items.length) % items.length];
    e.preventDefault();
    next.focus();
    next.click();
  };
  return { ref, onKeyDown };
}

/** Cara de mola: solo ojos y boca, hechos de luz. */
const MiniFace: React.FC<{ color: string; size: number }> = ({ color, size }) => (
  <svg width={size} height={size * 0.62} viewBox="0 0 40 25" aria-hidden="true" className="block">
    <ellipse cx="11" cy="8" rx="3.2" ry="4" fill={color} />
    <ellipse cx="29" cy="8" rx="3.2" ry="4" fill={color} />
    <path d="M13 18 Q20 23 27 18" fill="none" stroke={color} strokeWidth="2.6" strokeLinecap="round" />
  </svg>
);

const TeatroPreview: React.FC<{ t: ThemeMeta }> = ({ t }) => {
  const s = t.swatch;
  return (
    <div className="absolute inset-0" style={{ background: s.canvas }}>
      <div className="absolute inset-0" style={{ background: `radial-gradient(60% 75% at 50% 52%, ${hexAlpha(s.accent, 0.3)}, ${hexAlpha(s.accent2, 0.06)} 55%, transparent 76%)` }} />
      <div className="absolute left-[16%] right-[16%] top-[8%] h-[11%] rounded-full flex items-center justify-center gap-[5%]" style={{ background: hexAlpha(s.surface, 0.85), border: `1px solid ${hexAlpha(s.ink, 0.14)}` }}>
        {[0, 1, 2, 3].map((i) => (
          <span key={i} className="h-[28%] rounded-full" style={{ width: i === 0 ? "14%" : "10%", background: i === 0 ? s.accent : hexAlpha(s.ink, 0.28) }} />
        ))}
      </div>
      <div className="absolute left-1/2 top-[56%] -translate-x-1/2 -translate-y-1/2 aspect-square rounded-full flex items-center justify-center" style={{ width: "30%", background: `radial-gradient(circle at 40% 34%, ${hexAlpha(s.accent, 0.22)}, ${s.surface} 74%)`, border: `1px solid ${hexAlpha(s.ink, 0.12)}` }}>
        <MiniFace color={t.scheme === "dark" ? s.ink : s.accent} size={26} />
      </div>
      <div className="absolute left-[14%] right-[14%] bottom-[8%] h-[11%] rounded-full" style={{ background: hexAlpha(s.surface, 0.85), border: `1px solid ${hexAlpha(s.ink, 0.14)}` }} />
    </div>
  );
};

const VisionPreview: React.FC<{ t: ThemeMeta }> = ({ t }) => {
  const s = t.swatch;
  const rim = t.scheme === "dark" ? "rgba(255,255,255,0.28)" : "rgba(255,255,255,0.95)";
  const glass = hexAlpha(s.surface, t.scheme === "dark" ? 0.62 : 0.6);
  return (
    <div
      className="absolute inset-0"
      style={{
        background: `radial-gradient(70% 80% at 28% 30%, ${hexAlpha(s.accent2, 0.42)}, transparent 70%), radial-gradient(60% 70% at 90% 15%, ${hexAlpha(s.accent, 0.3)}, transparent 70%), ${s.canvas}`,
      }}
    >
      <div className="absolute left-[4%] top-[16%] bottom-[16%] w-[9%] rounded-[10px] flex flex-col items-center justify-center gap-[10%]" style={{ background: glass, boxShadow: `inset 0 1px 0 ${rim}, 0 8px 16px -8px rgba(0,0,0,0.35)` }}>
        {[0, 1, 2].map((i) => (
          <span key={i} className="w-[44%] aspect-square rounded-full" style={{ background: i === 0 ? s.accent : hexAlpha(s.ink, 0.3) }} />
        ))}
      </div>
      <div className="absolute left-[18%] right-[5%] top-[12%] bottom-[12%] rounded-[16px] flex items-center justify-center" style={{ background: glass, boxShadow: `inset 0 1px 0 ${rim}, 0 14px 28px -12px rgba(0,0,0,0.4)` }}>
        <div className="aspect-square rounded-full flex items-center justify-center" style={{ width: "34%", background: `radial-gradient(circle at 32% 26%, rgba(255,255,255,0.55), transparent 46%), ${s.accent2}`, boxShadow: `0 10px 22px -8px ${hexAlpha(s.accent2, 0.7)}` }}>
          <MiniFace color="#fffaf0" size={24} />
        </div>
      </div>
    </div>
  );
};

const JuguetePreview: React.FC<{ t: ThemeMeta }> = ({ t }) => {
  const s = t.swatch;
  const mono = t.id === "mono";
  const tile = (extra: React.CSSProperties): React.CSSProperties => ({
    border: mono ? `1.5px solid ${s.ink}` : "0",
    boxShadow: mono ? "none" : `0 6px 10px -6px ${hexAlpha(s.ink, 0.35)}`,
    borderRadius: mono ? 6 : t.id === "caramelo" ? 16 : 12,
    ...extra,
  });
  return (
    <div className="absolute inset-0" style={{ background: s.canvas }}>
      <div className="absolute left-1/2 -translate-x-1/2 top-[7%] h-[12%] w-[46%] rounded-full flex items-center justify-around px-[3%]" style={{ background: s.surface, border: mono ? `1.5px solid ${s.ink}` : "0", boxShadow: mono ? "none" : `0 4px 8px -4px ${hexAlpha(s.ink, 0.3)}` }}>
        <span className="h-[55%] w-[28%] rounded-full" style={{ background: s.ink }} />
        <span className="h-[30%] w-[18%] rounded-full" style={{ background: hexAlpha(s.ink, 0.3) }} />
        <span className="h-[30%] w-[18%] rounded-full" style={{ background: hexAlpha(s.ink, 0.3) }} />
      </div>
      <div className="absolute left-[6%] top-[26%] bottom-[8%] w-[50%] flex items-center justify-center" style={tile({ background: s.accent })}>
        <div className="aspect-square rounded-full flex items-center justify-center" style={{ width: "46%", background: mono || t.id === "caramelo" ? s.ink : s.accent2, border: mono ? 0 : undefined }}>
          <MiniFace color={t.scheme === "dark" ? s.accent : "#fff9ec"} size={22} />
        </div>
      </div>
      <div className="absolute right-[6%] top-[26%] w-[32%] h-[32%]" style={tile({ background: s.surface })}>
        <span className="absolute left-[14%] top-[22%] h-[14%] w-[52%] rounded-full" style={{ background: hexAlpha(s.ink, 0.7) }} />
        <span className="absolute left-[14%] top-[52%] h-[12%] w-[36%] rounded-full" style={{ background: hexAlpha(s.ink, 0.25) }} />
      </div>
      <div className="absolute right-[6%] bottom-[8%] w-[32%] h-[26%]" style={tile({ background: t.scheme === "dark" ? hexAlpha(s.accent2, 0.5) : hexAlpha(s.accent2, 0.35) })} />
    </div>
  );
};

const Preview: React.FC<{ design: DesignId; t: ThemeMeta }> = ({ design, t }) =>
  design === "teatro" ? <TeatroPreview t={t} /> : design === "vision" ? <VisionPreview t={t} /> : <JuguetePreview t={t} />;

export const AppearancePicker: React.FC<AppearancePickerProps> = ({ design, theme, onChange, themeForDesign }) => {
  const designArrows = useRadioArrows();
  const themeArrows = useRadioArrows();
  const current = designMeta(design);
  const themes = themesOf(design);
  const currentTheme = themeMeta(design, theme);

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <p id="appearance-design-label" className="text-xs text-fg-2">Diseño</p>
        <div
          ref={designArrows.ref}
          onKeyDown={designArrows.onKeyDown}
          role="radiogroup"
          aria-labelledby="appearance-design-label"
          className="grid grid-cols-1 min-[560px]:grid-cols-3 gap-2.5"
        >
          {DESIGNS.map((d) => {
            const selected = d.id === design;
            // La miniatura enseña el tema activo si es el diseño elegido; si no, el que se aplicaría.
            const previewTheme = themeMeta(d.id, selected ? theme : themeForDesign(d.id));
            return (
              <button
                key={d.id}
                type="button"
                role="radio"
                aria-checked={selected}
                tabIndex={selected ? 0 : -1}
                onClick={() => onChange(d.id, selected ? theme : themeForDesign(d.id))}
                className={`pressable ui-option group flex min-[560px]:block items-center gap-3 text-left rounded-2xl border p-2 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
                  selected ? "border-accent/55 bg-accent/10" : "border-line bg-surface hover:border-line-strong"
                }`}
              >
                <span className="relative block w-32 min-[560px]:w-full shrink-0 overflow-hidden rounded-xl border border-line" style={{ aspectRatio: "16 / 10" }} aria-hidden="true">
                  <Preview design={d.id} t={previewTheme} />
                </span>
                <span className="min-w-0 flex-1 min-[560px]:block">
                <span className="min-[560px]:mt-2 flex items-center gap-1.5 px-0.5">
                  <span className={`text-[13px] font-semibold ${selected ? "text-fg" : "text-fg-2 group-hover:text-fg"}`}>{d.name}</span>
                  {selected && <Check className="w-3.5 h-3.5 text-accent" aria-hidden="true" />}
                </span>
                <span className="block px-0.5 pb-0.5 text-[11.5px] leading-snug text-fg-2">{d.description}</span>
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="space-y-2">
        <p id="appearance-theme-label" className="text-xs text-fg-2">Tema de {current.name}</p>
        <div
          ref={themeArrows.ref}
          onKeyDown={themeArrows.onKeyDown}
          role="radiogroup"
          aria-labelledby="appearance-theme-label"
          className="flex flex-wrap gap-2"
        >
          {themes.map((t) => {
            const selected = t.id === theme;
            const s = t.swatch;
            return (
              <button
                key={t.id}
                type="button"
                role="radio"
                aria-checked={selected}
                aria-label={`${t.name}: ${t.description}`}
                tabIndex={selected ? 0 : -1}
                onClick={() => onChange(design, t.id)}
                className={`pressable ui-option inline-flex items-center gap-2 min-h-[44px] pl-2 pr-3.5 rounded-xl border text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
                  selected ? "border-accent/55 bg-accent/15 text-fg" : "border-line bg-surface text-fg-2 hover:text-fg hover:border-line-strong"
                }`}
              >
                <span
                  aria-hidden="true"
                  className="w-7 h-7 rounded-full shrink-0"
                  style={{
                    background: `conic-gradient(${s.canvas} 0 25%, ${s.surface} 0 50%, ${s.accent} 0 75%, ${s.accent2} 0)`,
                    boxShadow: `inset 0 0 0 1.5px ${hexAlpha(s.ink, 0.35)}`,
                  }}
                />
                {t.name}
              </button>
            );
          })}
        </div>
        <p className="text-xs text-fg-2" aria-live="polite">
          {currentTheme.name} · {currentTheme.description} {currentTheme.scheme === "dark" ? "Esquema oscuro." : "Esquema claro."}
        </p>
      </div>
    </div>
  );
};
