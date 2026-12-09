import React, { useEffect, useState } from "react";
import { ArrowUpRight, Check, ChevronDown, ChevronUp, Mic, Sparkles, X } from "lucide-react";
import type { AgentDetailResponse, AgentId } from "../types";
import { OrganicFaceSvg, ROLE_PROFILES } from "./IanFace";
import { ModalShell, useReducedMotion } from "./uiMotion";

interface AgentInspectorModalProps {
  open: boolean;
  loading: boolean;
  agent: AgentDetailResponse | null;
  onClose: () => void;
  onQuickAsk?: (prompt: string) => void;
  onSavePrompt?: (agentId: string, customInstructions: string) => Promise<void>;
}

const PERSONALITY_PROMPTS: Record<
  Exclude<AgentId, "stt">,
  { bio: string; prompts: string[] }
> = {
  orchestrator: {
    bio: "Estoy al frente de la escena: entiendo lo que necesitas, coordino al equipo adecuado y te doy una respuesta clara sin rodeos.",
    prompts: [
      "¿Cómo llevo hoy la agenda y las notas?",
      "Hazme un resumen rápido de cómo va mi mes",
      "¿Qué sabes ya sobre mis preferencias?",
    ],
  },
  calendar: {
    bio: "Cuido tu tiempo y tus calendarios. Detecto solapamientos antes de agendar y te propongo siempre el hueco más cómodo.",
    prompts: [
      "¿Qué tengo hoy en el calendario?",
      "Busca huecos libres esta semana",
      "Organízame el día de mañana",
    ],
  },
  librarian: {
    bio: "Guardo tu memoria escrita en Obsidian ordenada, sin notas duplicadas y respaldada automáticamente con Git.",
    prompts: [
      "Resume mis notas más recientes",
      "¿Qué proyectos tengo activos en Notas?",
      "Anota una idea rápida en mi inbox",
    ],
  },
  finance: {
    bio: "Analizo tus movimientos de Google Sheets separando gasto real de inversión, siempre en modo lectura y comparado con tu media.",
    prompts: [
      "¿Cuánto llevo gastado este mes?",
      "Compara mis categorías con la media histórica",
      "¿Cómo va mi ritmo de ahorro?",
    ],
  },
  engineer: {
    bio: "Conozco la arquitectura del proyecto, los modelos de cada compañero y los últimos cambios del repositorio.",
    prompts: [
      "¿Qué últimos cambios se hicieron en la app?",
      "Explícame cómo funciona el equipo por dentro",
      "¿Qué modelos usa cada especialista?",
    ],
  },
  graphics: {
    bio: "Transformo tus cifras de gastos o agenda en rankings claros, curvas suaves y tablas interactivas tanto para la web como para Telegram.",
    prompts: [
      "Hazme una gráfica de gastos de este mes",
      "Compara mis gastos frente a la media histórica",
      "Muéstrame una tabla visual con mis categorías",
    ],
  },
  memory: {
    bio: "Escucho tus manías, tono favorito y correcciones para que todo el equipo se adapte a ti en próximas conversaciones.",
    prompts: [
      "¿Qué preferencias mías recuerdas?",
      "Lista mis reglas activas actuales",
      "Recuerda que prefiero respuestas directas",
    ],
  },
};

export const AgentInspectorModal: React.FC<AgentInspectorModalProps> = ({
  open,
  loading,
  agent,
  onClose,
  onQuickAsk,
  onSavePrompt,
}) => {
  const [techOpen, setTechOpen] = useState(false);
  const [customDraft, setCustomDraft] = useState("");
  const [savingPrompt, setSavingPrompt] = useState(false);
  const [savedPromptOk, setSavedPromptOk] = useState(false);
  const reducedMotion = useReducedMotion();

  useEffect(() => {
    if (open) {
      setTechOpen(false);
      setSavedPromptOk(false);
    }
    setCustomDraft(agent?.custom_instructions || "");
  }, [open, agent?.id, agent?.custom_instructions]);

  const handleSaveCustomPrompt = async () => {
    if (!agent || !onSavePrompt || savingPrompt) return;
    setSavingPrompt(true);
    try {
      await onSavePrompt(agent.id, customDraft);
      setSavedPromptOk(true);
      window.setTimeout(() => setSavedPromptOk(false), 2000);
    } finally {
      setSavingPrompt(false);
    }
  };

  const roleKey = (
    agent?.id && agent.id in ROLE_PROFILES ? agent.id : "orchestrator"
  ) as Exclude<AgentId, "stt">;
  const profile = ROLE_PROFILES[roleKey];
  const accent = agent?.color || profile.color;
  const persona = PERSONALITY_PROMPTS[roleKey];

  const handlePromptClick = (prompt: string) => {
    onClose();
    if (onQuickAsk) onQuickAsk(prompt);
  };

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      labelledBy="inspector-agent-title"
      backdropClassName="bg-black/65 backdrop-blur-sm"
      panelClassName="glass-dropdown w-full max-w-lg max-h-[88vh] rounded-3xl overflow-hidden flex flex-col shadow-2xl border border-white/10"
    >
      {/* Top close action over soft spotlight */}
      <div
        className="relative px-6 pt-6 pb-5 text-center border-b border-white/10 shrink-0"
        style={{
          background: `radial-gradient(75% 110% at 50% 10%, ${accent}24 0%, transparent 72%)`,
        }}
      >
        <button
          type="button"
          onClick={onClose}
          aria-label="Cerrar tarjeta de compañero"
          className="pressable absolute top-4 right-4 p-2 rounded-xl text-slate-400 hover:text-white hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>

        {/* Living Animated Character Portrait */}
        <div className="flex flex-col items-center">
          <div
            className="w-24 h-24 rounded-full flex items-center justify-center agent-orb-surface mb-3.5"
            style={
              {
                border: `1.5px solid ${accent}`,
                boxShadow: `0 10px 34px ${accent}38, inset 0 0 22px ${accent}1f`,
                "--agent-color": accent,
              } as React.CSSProperties
            }
          >
            <OrganicFaceSvg
              role={roleKey}
              state="idle"
              sizeClass="w-20 h-14"
              paused={!open}
              reducedMotion={reducedMotion}
            />
          </div>

          <h2
            id="inspector-agent-title"
            className="font-display text-2xl font-medium tracking-tight text-slate-100"
          >
            {agent?.name || profile.name}
          </h2>
          <p className="text-[11px] uppercase tracking-[0.16em] font-medium mt-0.5" style={{ color: accent }}>
            {agent?.profession || profile.profession}
          </p>

          <p className="text-xs text-slate-300 mt-3 leading-relaxed max-w-sm">
            {persona.bio}
          </p>

          {agent && (
            <div className="mt-3.5 inline-flex flex-wrap items-center justify-center gap-2 text-[11px] text-slate-400">
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/10">
                <Mic className="w-3 h-3" style={{ color: accent }} aria-hidden="true" />
                Voz {agent.voice.replace("es-ES-", "").replace("Neural", "")}
              </span>
              <span className="px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/10 font-mono text-[10.5px]">
                {agent.model}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Body: Human Prompts + Skills + Learned Memory */}
      <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
        {loading ? (
          <div className="py-8 text-center text-xs text-slate-400">Cargando ficha de {profile.name}…</div>
        ) : (
          <>
            {/* Interactive Prompt Starters */}
            <div>
              <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-2.5">
                Pídele algo ahora
              </p>
              <div className="space-y-2">
                {persona.prompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => handlePromptClick(prompt)}
                    className="pressable w-full text-left px-3.5 py-2.5 rounded-2xl bg-white/[0.03] hover:bg-white/[0.07] border border-white/10 flex items-center justify-between gap-3 group transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                  >
                    <span className="text-xs text-slate-100 leading-snug">{prompt}</span>
                    <ArrowUpRight
                      className="w-3.5 h-3.5 text-slate-400 group-hover:text-slate-100 shrink-0 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5"
                      aria-hidden="true"
                    />
                  </button>
                ))}
              </div>
            </div>

            {/* Strengths cleanly summarized */}
            {agent && agent.skills.length > 0 && (
              <div>
                <div className="flex items-center gap-1.5 text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-2">
                  <Sparkles className="w-3 h-3" style={{ color: accent }} aria-hidden="true" />
                  <span>Especialidades</span>
                </div>
                <ul className="space-y-1.5 text-xs text-slate-300">
                  {agent.skills.map((skill) => (
                    <li key={skill} className="flex items-center gap-2.5">
                      <span
                        aria-hidden="true"
                        className="w-1.5 h-1.5 rounded-full shrink-0"
                        style={{ backgroundColor: accent }}
                      />
                      <span>{skill}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Personal Memory Rules (only if Maia stored any for this role) */}
            {agent && agent.learned_preferences.length > 0 && (
              <div>
                <p className="text-[11px] uppercase tracking-[0.14em] text-slate-400 mb-2">
                  Lo que recuerda de ti
                </p>
                <div className="divide-y divide-white/8 border-y border-white/8">
                  {agent.learned_preferences.map((p) => (
                    <div key={p.id} className="py-2 text-xs text-slate-200 leading-relaxed">
                      {p.rule_text}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Quiet collapsible developer details */}
            {agent && (
              <div className="pt-2 border-t border-white/10">
                <button
                  type="button"
                  onClick={() => setTechOpen((v) => !v)}
                  aria-expanded={techOpen}
                  className="w-full flex items-center justify-between text-[11px] text-slate-500 hover:text-slate-300 py-1 focus-visible:outline-none"
                >
                  <span>Personalidad, prompt y consumo ({agent.metrics.runs_count} turnos)</span>
                  {techOpen ? (
                    <ChevronUp className="w-3.5 h-3.5" aria-hidden="true" />
                  ) : (
                    <ChevronDown className="w-3.5 h-3.5" aria-hidden="true" />
                  )}
                </button>

                {techOpen && (
                  <div className="mt-3 space-y-3 text-[11px] text-slate-400">
                    {onSavePrompt && (
                      <div className="space-y-1.5">
                        <label
                          htmlFor="agent-custom-prompt"
                          className="text-[10px] uppercase tracking-wider text-slate-400 block"
                        >
                          Personalidad e instrucciones extra (en vivo)
                        </label>
                        <textarea
                          id="agent-custom-prompt"
                          rows={3}
                          value={customDraft}
                          onChange={(e) => setCustomDraft(e.target.value)}
                          placeholder={`Ej.: Háblame más cercano, prioriza notas en 04_Recursos...`}
                          className="w-full rounded-xl bg-white/[0.04] border border-white/10 p-2.5 text-xs text-slate-100 placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
                        />
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[10px] text-slate-500">
                            Se añade al prompt base al instante sin reiniciar Docker.
                          </span>
                          <button
                            type="button"
                            onClick={handleSaveCustomPrompt}
                            disabled={savingPrompt}
                            className="pressable px-3 py-1 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/35 text-amber-100 text-[11px] inline-flex items-center gap-1"
                          >
                            {savedPromptOk ? (
                              <>
                                <Check className="w-3 h-3 text-emerald-300" /> Guardado
                              </>
                            ) : savingPrompt ? (
                              "Guardando…"
                            ) : (
                              "Guardar personalidad"
                            )}
                          </button>
                        </div>
                      </div>
                    )}
                    <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono-tabular">
                      <span>Tokens In: {agent.metrics.input_tokens.toLocaleString()}</span>
                      <span>Out: {agent.metrics.output_tokens.toLocaleString()}</span>
                      <span>Coste est.: ${agent.metrics.estimated_cost_usd.toFixed(4)}</span>
                    </div>
                    {agent.tools.length > 0 && (
                      <div className="space-y-1">
                        <p className="text-[10px] uppercase tracking-wider text-slate-500">
                          Herramientas ({agent.tools.length})
                        </p>
                        {agent.tools.map((t) => (
                          <div key={t.name} className="font-mono text-[10.5px] text-slate-300 truncate">
                            · {t.name}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </ModalShell>
  );
};
