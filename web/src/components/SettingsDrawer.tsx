import React, { useEffect, useState } from "react";
import { Check, Moon, Settings as SettingsIcon, Sun, Volume2, X } from "lucide-react";
import type { RuntimeSettingsResponse, ThemeMode, VoiceReplyPolicy } from "../types";
import { ROLE_PROFILES } from "./IanFace";
import { AgentTitle } from "./AgentTitle";

interface SettingsDrawerProps {
  open: boolean;
  settings: RuntimeSettingsResponse | null;
  onSave: (patch: Partial<RuntimeSettingsResponse>) => Promise<void>;
  onClose: () => void;
}

export const SettingsDrawer: React.FC<SettingsDrawerProps> = ({ open, settings, onSave, onClose }) => {
  const [theme, setTheme] = useState<ThemeMode>("dark");
  const [voicePolicy, setVoicePolicy] = useState<VoiceReplyPolicy>("match_input");
  const [maxHistory, setMaxHistory] = useState(12);
  const [ttsMaxChars, setTtsMaxChars] = useState(600);
  const [agentModels, setAgentModels] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [savedFeedback, setSavedFeedback] = useState(false);

  useEffect(() => {
    if (!settings) return;
    setTheme(settings.theme);
    setVoicePolicy(settings.voice_reply_policy);
    setMaxHistory(settings.max_history_messages);
    setTtsMaxChars(settings.tts_max_chars);
    setAgentModels(settings.agent_models || {});
  }, [settings]);

  if (!open) return null;

  const handleApply = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await onSave({
        theme,
        voice_reply_policy: voicePolicy,
        max_history_messages: maxHistory,
        tts_max_chars: ttsMaxChars,
        agent_models: agentModels,
      });
      setSavedFeedback(true);
      window.setTimeout(() => setSavedFeedback(false), 1800);
    } finally {
      setSaving(false);
    }
  };

  return (
    <aside className="fixed inset-y-0 right-0 z-40 w-full max-w-xl glass-drawer flex flex-col shadow-2xl">
      <div className="flex items-center justify-between px-6 py-5 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-cyan-500/15 border border-cyan-400/30 flex items-center justify-center text-cyan-300">
            <SettingsIcon className="w-4 h-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">Configuración</h2>
            <p className="text-xs text-slate-400">Apariencia, voz por tipo de entrada, modelos y memoria</p>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      <form onSubmit={handleApply} className="flex-1 overflow-y-auto p-6 space-y-6">
        {/* Theme */}
        <div className="glass-pill rounded-2xl p-4 space-y-3">
          <label className="text-xs uppercase tracking-wider text-slate-400 block">Apariencia</label>
          <div className="grid grid-cols-2 gap-2.5">
            <button
              type="button"
              onClick={() => setTheme("dark")}
              className={`p-3 rounded-xl border text-xs font-medium flex items-center justify-center gap-2 transition ${
                theme === "dark"
                  ? "border-cyan-400/60 bg-cyan-500/15 text-white"
                  : "border-white/10 text-slate-400 hover:text-white"
              }`}
            >
              <Moon className="w-4 h-4" /> Modo Oscuro
            </button>
            <button
              type="button"
              onClick={() => setTheme("light")}
              className={`p-3 rounded-xl border text-xs font-medium flex items-center justify-center gap-2 transition ${
                theme === "light"
                  ? "border-cyan-400/60 bg-cyan-500/15 text-white"
                  : "border-white/10 text-slate-400 hover:text-white"
              }`}
            >
              <Sun className="w-4 h-4" /> Modo Claro
            </button>
          </div>
        </div>

        {/* Voice reply policy */}
        <div className="glass-pill rounded-2xl p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-slate-400">
            <Volume2 className="w-3.5 h-3.5" /> Respuesta por voz (es-ES)
          </div>
          <div className="space-y-2">
            {(
              [
                {
                  id: "match_input",
                  title: "Solo cuando hablo (Por defecto)",
                  desc: "Texto -> responde por escrito. Llamada/Audio -> responde hablando.",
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
                onClick={() => setVoicePolicy(opt.id)}
                className={`w-full text-left p-3 rounded-xl border transition ${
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
              <span>Límite de caracteres hablados (TTS)</span>
              <span className="font-mono-tabular text-slate-200">{ttsMaxChars}</span>
            </div>
            <input
              type="range"
              min={150}
              max={1500}
              step={50}
              value={ttsMaxChars}
              onChange={(e) => setTtsMaxChars(Number(e.target.value))}
              className="w-full accent-cyan-400"
            />
          </div>
        </div>

        {/* Context window */}
        <div className="glass-pill rounded-2xl p-4 space-y-2">
          <div className="flex justify-between text-xs text-slate-400">
            <span>Mensajes de contexto que recuerda el agente</span>
            <span className="font-mono-tabular text-cyan-300">{maxHistory} mensajes</span>
          </div>
          <input
            type="range"
            min={4}
            max={40}
            step={2}
            value={maxHistory}
            onChange={(e) => setMaxHistory(Number(e.target.value))}
            className="w-full accent-cyan-400"
          />
        </div>

        {/* Models per agent */}
        <div className="glass-pill rounded-2xl p-4 space-y-3">
          <label className="text-xs uppercase tracking-wider text-slate-400 block">
            Modelos por Agente (Gemini / Antigravity)
          </label>
          <div className="space-y-2.5">
            {Object.values(ROLE_PROFILES).map((prof) => (
              <div key={prof.id} className="flex items-center justify-between gap-3">
                <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
                <select
                  value={agentModels[prof.id] || settings?.specialist_model || "gemini-3.1-flash-lite"}
                  onChange={(e) =>
                    setAgentModels((prev) => ({
                      ...prev,
                      [prof.id]: e.target.value,
                    }))
                  }
                  className="bg-slate-900 border border-white/10 rounded-xl px-2.5 py-1.5 text-xs text-slate-200 max-w-[230px]"
                >
                  {(settings?.available_models || []).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>
        </div>

        <button
          type="submit"
          disabled={saving}
          className="w-full py-2.5 rounded-xl bg-cyan-500/25 hover:bg-cyan-500/35 border border-cyan-400/40 text-white text-xs font-semibold flex items-center justify-center gap-2 transition"
        >
          {savedFeedback ? (
            <>
              <Check className="w-4 h-4 text-emerald-300" /> Guardado en tiempo real
            </>
          ) : saving ? (
            "Aplicando..."
          ) : (
            "Guardar configuración"
          )}
        </button>
      </form>
    </aside>
  );
};
