import React, { useEffect, useRef, useState } from "react";
import { Check, Moon, Settings as SettingsIcon, Sun, Volume2, X } from "lucide-react";
import type { RuntimeSettingsResponse, ThemeMode, VoiceReplyPolicy, WritingTone } from "../types";
import { ROLE_PROFILES } from "./IanFace";
import { AgentTitle } from "./AgentTitle";
import { DrawerShell } from "./uiMotion";

interface SettingsDrawerProps {
  open: boolean;
  settings: RuntimeSettingsResponse | null;
  onSave: (patch: Partial<RuntimeSettingsResponse>) => Promise<void>;
  onClose: () => void;
}

export const SettingsDrawer: React.FC<SettingsDrawerProps> = ({ open, settings, onSave, onClose }) => {
  const [theme, setTheme] = useState<ThemeMode>("dark");
  const [voicePolicy, setVoicePolicy] = useState<VoiceReplyPolicy>("match_input");
  const [writingTone, setWritingTone] = useState<WritingTone>("cercano");
  const [maxHistory, setMaxHistory] = useState(12);
  const [ttsMaxChars, setTtsMaxChars] = useState(600);
  const [agentModels, setAgentModels] = useState<Record<string, string>>({});
  const [engineerSdkModel, setEngineerSdkModel] = useState("gemini-4-hydrogen");
  const [engineerUseVertex, setEngineerUseVertex] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedFeedback, setSavedFeedback] = useState(false);
  const savedTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!settings) return;
    setTheme(settings.theme);
    setVoicePolicy(settings.voice_reply_policy);
    setWritingTone((settings.writing_tone as WritingTone) || "cercano");
    setMaxHistory(settings.max_history_messages);
    setTtsMaxChars(settings.tts_max_chars);
    setAgentModels(settings.agent_models || {});
    setEngineerSdkModel(settings.engineer_sdk_model || "gemini-4-hydrogen");
    setEngineerUseVertex(Boolean(settings.engineer_use_vertex));
  }, [settings]);

  useEffect(() => {
    return () => {
      if (savedTimerRef.current) {
        window.clearTimeout(savedTimerRef.current);
      }
    };
  }, []);

  const handleApply = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await onSave({
        theme,
        voice_reply_policy: voicePolicy,
        writing_tone: writingTone,
        max_history_messages: maxHistory,
        tts_max_chars: ttsMaxChars,
        agent_models: agentModels,
        engineer_sdk_model: engineerSdkModel,
        engineer_use_vertex: engineerUseVertex,
      });
      setSavedFeedback(true);
      if (savedTimerRef.current) window.clearTimeout(savedTimerRef.current);
      savedTimerRef.current = window.setTimeout(() => setSavedFeedback(false), 1800);
    } finally {
      setSaving(false);
    }
  };

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="settings-drawer-title" maxWidthClass="max-w-xl">
      <div className="flex items-center justify-between px-6 py-5 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-cyan-500/15 border border-cyan-400/30 flex items-center justify-center text-cyan-300">
            <SettingsIcon className="w-4 h-4" aria-hidden="true" />
          </div>
          <div>
            <h2 id="settings-drawer-title" className="font-display text-lg font-semibold text-white">
              Configuración
            </h2>
            <p className="text-xs text-slate-400">Apariencia, voz por tipo de entrada, modelos y memoria</p>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Cerrar configuración"
          className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
          title="Cerrar (Esc)"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>
      </div>

      <form onSubmit={handleApply} className="flex-1 overflow-y-auto p-6 space-y-6">
        {/* Theme */}
        <div className="glass-pill rounded-2xl p-4 space-y-3">
          <span className="text-xs uppercase tracking-wider text-slate-400 block">Apariencia</span>
          <div className="grid grid-cols-2 gap-2.5" role="group" aria-label="Tema de apariencia">
            <button
              type="button"
              aria-pressed={theme === "dark"}
              onClick={() => setTheme("dark")}
              className={`pressable p-3 rounded-xl border text-xs font-medium flex items-center justify-center gap-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 ${
                theme === "dark"
                  ? "border-cyan-400/60 bg-cyan-500/15 text-white"
                  : "border-white/10 text-slate-400 hover:text-white"
              }`}
            >
              <Moon className="w-4 h-4" aria-hidden="true" /> Modo Oscuro
            </button>
            <button
              type="button"
              aria-pressed={theme === "light"}
              onClick={() => setTheme("light")}
              className={`pressable p-3 rounded-xl border text-xs font-medium flex items-center justify-center gap-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 ${
                theme === "light"
                  ? "border-cyan-400/60 bg-cyan-500/15 text-white"
                  : "border-white/10 text-slate-400 hover:text-white"
              }`}
            >
              <Sun className="w-4 h-4" aria-hidden="true" /> Modo Claro
            </button>
          </div>
        </div>

        {/* Voice reply policy */}
        <div className="glass-pill rounded-2xl p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-slate-400">
            <Volume2 className="w-3.5 h-3.5" aria-hidden="true" /> Respuesta por voz (es-ES)
          </div>
          <div className="space-y-2" role="radiogroup" aria-label="Política de respuesta por voz">
            {(
              [
                {
                  id: "match_input",
                  title: "Solo cuando hablo (Por defecto)",
                  desc: "Texto → responde por escrito. Llamada/Audio → responde hablando.",
                },
                {
                  id: "always",
                  title: "Siempre con voz",
                  desc: "Reproduce voz automáticamente también en mensajes escritos.",
                },
                {
                  id: "never",
                  title: "Silenciada (Solo texto)",
                  desc: "Desactiva cualquier síntesis de voz en la web.",
                },
              ] as const
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                role="radio"
                aria-checked={voicePolicy === opt.id}
                onClick={() => setVoicePolicy(opt.id)}
                className={`pressable w-full text-left p-3 rounded-xl border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 ${
                  voicePolicy === opt.id
                    ? "border-cyan-400/55 bg-cyan-500/12"
                    : "border-white/10 bg-white/[0.02] hover:border-white/25"
                }`}
              >
                <div className="text-xs font-semibold text-white">{opt.title}</div>
                <div className="text-[11px] text-slate-400 mt-0.5">{opt.desc}</div>
              </button>
            ))}
          </div>

          <div className="pt-2">
            <div className="flex justify-between text-xs text-slate-400 mb-1">
              <label htmlFor="settings-tts-max-chars">Límite de caracteres hablados (TTS)</label>
              <span className="font-mono-tabular text-slate-200">{ttsMaxChars}</span>
            </div>
            <input
              id="settings-tts-max-chars"
              type="range"
              min={150}
              max={1500}
              step={50}
              value={ttsMaxChars}
              onChange={(e) => setTtsMaxChars(Number(e.target.value))}
              className="w-full accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 rounded"
            />
          </div>
        </div>

        {/* Context window */}
        <div className="glass-pill rounded-2xl p-4 space-y-2">
          <div className="flex justify-between text-xs text-slate-400">
            <label htmlFor="settings-max-history">Mensajes de contexto que recuerda el agente</label>
            <span className="font-mono-tabular text-cyan-300">{maxHistory} mensajes</span>
          </div>
          <input
            id="settings-max-history"
            type="range"
            min={4}
            max={40}
            step={2}
            value={maxHistory}
            onChange={(e) => setMaxHistory(Number(e.target.value))}
            className="w-full accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 rounded"
          />
        </div>

        {/* Models per agent */}
        <div className="glass-pill rounded-2xl p-4 space-y-3">
          <div className="space-y-1.5">
            <span className="text-xs uppercase tracking-wider text-slate-400 block">
              Modelos por Agente (Gemini bajo coste / Antigravity SDK)
            </span>
            <p className="text-[11px] text-slate-400">
              <code className="text-emerald-300">gemini-3.1-flash-lite</code> responde en ~1-4s; <code className="text-amber-300">gemini-4-hydrogen</code> tarda ~12s/paso.
            </p>
            <div className="grid grid-cols-2 gap-2 pt-1">
              <button
                type="button"
                onClick={() => {
                  const fastMap: Record<string, string> = {};
                  for (const id of Object.keys(ROLE_PROFILES)) {
                    fastMap[id] = "gemini-3.1-flash-lite";
                  }
                  setAgentModels(fastMap);
                  setEngineerSdkModel("gemini-4-hydrogen");
                }}
                className="pressable py-1.5 px-2.5 rounded-xl border border-emerald-400/35 bg-emerald-500/10 hover:bg-emerald-500/20 text-[11px] text-emerald-200 font-medium text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400/70"
              >
                ⚡ Ultra rápido (Flash-Lite)
              </button>
              <button
                type="button"
                onClick={() => {
                  const proMap: Record<string, string> = {};
                  for (const id of Object.keys(ROLE_PROFILES)) {
                    proMap[id] = id === "orchestrator" || id === "engineer" ? "gemini-4-hydrogen" : "gemini-3.1-flash-lite";
                  }
                  setAgentModels(proMap);
                  setEngineerSdkModel("gemini-4-hydrogen");
                }}
                className="pressable py-1.5 px-2.5 rounded-xl border border-violet-400/35 bg-violet-500/10 hover:bg-violet-500/20 text-[11px] text-violet-200 font-medium text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/70"
              >
                🧠 Hydrogen en Ian + Valencia
              </button>
            </div>
          </div>
          <div className="space-y-2.5">
            {Object.values(ROLE_PROFILES).map((prof) => {
              const selectId = `agent-model-${prof.id}`;
              return (
                <div key={prof.id} className="flex items-center justify-between gap-3">
                  <label htmlFor={selectId} className="cursor-pointer">
                    <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
                    {prof.id === "engineer" && (
                      <span className="block text-[10px] text-slate-400">Planear, auditar y responder</span>
                    )}
                  </label>
                  <select
                    id={selectId}
                    value={agentModels[prof.id] || settings?.specialist_model || "gemini-3.1-flash-lite"}
                    onChange={(e) =>
                      setAgentModels((prev) => ({
                        ...prev,
                        [prof.id]: e.target.value,
                      }))
                    }
                    style={{ backgroundColor: "var(--surface-select)" }}
                    className="border border-white/10 rounded-xl px-2.5 py-1.5 text-xs text-slate-200 max-w-[230px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
                  >
                    {(settings?.available_models || []).map((m) => (
                      <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                </div>
              );
            })}
          </div>
        </div>

        {/* Writing tone selector for the entire fleet */}
        <div className="glass-pill rounded-2xl p-4 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs uppercase tracking-wider text-slate-400 block">Tono de escritura</span>
            <span className="text-[11px] text-slate-500">Aplicado a Ian y especialistas</span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            {(
              [
                ["cercano", "Cercano y humano"],
                ["equilibrado", "Equilibrado"],
                ["directo", "Directo"],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                aria-pressed={writingTone === val}
                onClick={() => setWritingTone(val)}
                className={`pressable py-2 px-2 rounded-xl border text-xs transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 ${
                  writingTone === val
                    ? "border-cyan-400/50 bg-cyan-500/15 text-white font-medium"
                    : "border-white/10 text-slate-400 hover:text-white"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* Dedicated Engineering Antigravity SDK config (Valencia) */}
        <div className="glass-pill rounded-2xl p-4 space-y-3 border border-violet-400/20">
          <div className="flex items-center justify-between">
            <span className="text-xs uppercase tracking-wider text-violet-300 block">
              Ingeniería · Antigravity SDK (Valencia)
            </span>
            <span className="text-[10px] px-2 py-0.5 rounded-full bg-violet-500/15 text-violet-200 border border-violet-400/30">
              Implementar / Código
            </span>
          </div>

          <div className="space-y-2">
            <label htmlFor="engineer-sdk-model" className="text-xs text-slate-300 block">
              Modelo para programar con Antigravity SDK
            </label>
            <select
              id="engineer-sdk-model"
              value={engineerSdkModel}
              onChange={(e) => setEngineerSdkModel(e.target.value)}
              style={{ backgroundColor: "var(--surface-select)" }}
              className="w-full border border-white/10 rounded-xl px-3 py-2 text-xs text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/70"
            >
              {(settings?.available_sdk_models || settings?.available_models || []).map((m) => (
                <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
                  {m.label}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={engineerSdkModel}
              onChange={(e) => setEngineerSdkModel(e.target.value)}
              placeholder="ID exacto (ej: gemini-4-hydrogen)"
              className="w-full rounded-xl bg-black/20 border border-white/10 px-3 py-1.5 text-[11px] font-mono-tabular text-slate-300 placeholder:text-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/70"
            />
          </div>

          <label className="flex items-center justify-between gap-3 pt-1 cursor-pointer">
            <span className="text-xs text-slate-300">
              Usar endpoint Vertex Express para Antigravity SDK
            </span>
            <input
              type="checkbox"
              checked={engineerUseVertex}
              onChange={(e) => setEngineerUseVertex(e.target.checked)}
              className="w-4 h-4 accent-violet-400 rounded"
            />
          </label>
        </div>

        <button
          type="submit"
          disabled={saving}
          aria-live="polite"
          className="pressable w-full py-2.5 rounded-xl bg-cyan-500/25 hover:bg-cyan-500/35 border border-cyan-400/40 text-white text-xs font-semibold flex items-center justify-center gap-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 disabled:opacity-60"
        >
          {savedFeedback ? (
            <>
              <Check className="w-4 h-4 text-emerald-300" aria-hidden="true" /> Guardado en tiempo real
            </>
          ) : saving ? (
            "Aplicando…"
          ) : (
            "Guardar configuración"
          )}
        </button>
      </form>
    </DrawerShell>
  );
};
