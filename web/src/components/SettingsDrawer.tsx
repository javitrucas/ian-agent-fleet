import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Code2,
  Cpu,
  KeyRound,
  Moon,
  RotateCcw,
  Settings as SettingsIcon,
  Sliders,
  Sparkles,
  Sun,
  Terminal,
  Volume2,
  X,
  Zap,
} from "lucide-react";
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

type SettingsTab = "general" | "models" | "sdk";

function isAgyBridgeModel(modelId: string | undefined): boolean {
  const clean = (modelId || "").trim().toLowerCase();
  return clean.startsWith("agy-cli/") || clean === "agy-cli";
}

function sameModelsMap(a: Record<string, string>, b: Record<string, string>): boolean {
  const keys = Array.from(new Set([...Object.keys(a), ...Object.keys(b)]));
  return keys.every((k) => (a[k] || "") === (b[k] || ""));
}

export const SettingsDrawer: React.FC<SettingsDrawerProps> = ({ open, settings, onSave, onClose }) => {
  const [activeTab, setActiveTab] = useState<SettingsTab>("general");
  const [theme, setTheme] = useState<ThemeMode>("dark");
  const [voicePolicy, setVoicePolicy] = useState<VoiceReplyPolicy>("match_input");
  const [writingTone, setWritingTone] = useState<WritingTone>("cercano");
  const [maxHistory, setMaxHistory] = useState(12);
  const [ttsMaxChars, setTtsMaxChars] = useState(600);
  const [agentModels, setAgentModels] = useState<Record<string, string>>({});
  const [engineerSdkModel, setEngineerSdkModel] = useState("gemini-4-hydrogen");
  const [engineerUseVertex, setEngineerUseVertex] = useState(false);
  const [customSdkInput, setCustomSdkInput] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedFeedback, setSavedFeedback] = useState(false);
  const savedTimerRef = useRef<number | null>(null);

  const syncFromSettings = (s: RuntimeSettingsResponse | null) => {
    if (!s) return;
    setTheme(s.theme);
    setVoicePolicy(s.voice_reply_policy);
    setWritingTone((s.writing_tone as WritingTone) || "cercano");
    setMaxHistory(s.max_history_messages);
    setTtsMaxChars(s.tts_max_chars);
    setAgentModels(s.agent_models || {});
    const sdkModel = s.engineer_sdk_model || "gemini-4-hydrogen";
    setEngineerSdkModel(sdkModel);
    const knownSdk = (s.available_sdk_models || s.available_models || []).some((m) => m.id === sdkModel);
    setCustomSdkInput(!knownSdk);
    setEngineerUseVertex(Boolean(s.engineer_use_vertex));
  };

  useEffect(() => {
    syncFromSettings(settings);
  }, [settings]);

  useEffect(() => {
    return () => {
      if (savedTimerRef.current) {
        window.clearTimeout(savedTimerRef.current);
      }
    };
  }, []);

  const isDirty = useMemo(() => {
    if (!settings) return false;
    return (
      theme !== settings.theme ||
      voicePolicy !== settings.voice_reply_policy ||
      writingTone !== ((settings.writing_tone as WritingTone) || "cercano") ||
      maxHistory !== settings.max_history_messages ||
      ttsMaxChars !== settings.tts_max_chars ||
      engineerSdkModel !== (settings.engineer_sdk_model || "gemini-4-hydrogen") ||
      engineerUseVertex !== Boolean(settings.engineer_use_vertex) ||
      !sameModelsMap(agentModels, settings.agent_models || {})
    );
  }, [
    settings,
    theme,
    voicePolicy,
    writingTone,
    maxHistory,
    ttsMaxChars,
    engineerSdkModel,
    engineerUseVertex,
    agentModels,
  ]);

  const bridgeModels = useMemo(
    () => (settings?.available_models || []).filter((m) => isAgyBridgeModel(m.id)),
    [settings?.available_models],
  );
  const apiModels = useMemo(
    () => (settings?.available_models || []).filter((m) => !isAgyBridgeModel(m.id)),
    [settings?.available_models],
  );
  const sdkBridgeModels = useMemo(
    () =>
      (settings?.available_sdk_models || settings?.available_models || []).filter((m) =>
        isAgyBridgeModel(m.id),
      ),
    [settings?.available_sdk_models, settings?.available_models],
  );
  const sdkDirectModels = useMemo(
    () =>
      (settings?.available_sdk_models || settings?.available_models || []).filter(
        (m) => !isAgyBridgeModel(m.id),
      ),
    [settings?.available_sdk_models, settings?.available_models],
  );

  const bridgeOnline = Boolean(
    settings?.agy_bridge_status?.reachable && settings?.agy_bridge_status?.agy_installed,
  );
  const anyAgentUsesBridge = useMemo(
    () => Object.values(agentModels).some((m) => isAgyBridgeModel(m)),
    [agentModels],
  );
  const sdkUsesBridge = isAgyBridgeModel(engineerSdkModel);

  const handleApply = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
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
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-5 border-b border-white/10 shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-amber-500/15 border border-amber-400/30 flex items-center justify-center text-amber-300">
            <SettingsIcon className="w-4 h-4" aria-hidden="true" />
          </div>
          <div>
            <h2 id="settings-drawer-title" className="font-display text-lg font-medium text-white tracking-tight">
              Configuración
            </h2>
            <p className="text-xs text-slate-400">Experiencia, rutas de IA y motor de ingeniería</p>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Cerrar configuración"
          className="pressable p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
          title="Cerrar (Esc)"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>
      </div>

      {/* Clean 3-tab navigation separating daily UX vs Model routing vs Engineering SDK */}
      <div className="px-6 py-2.5 border-b border-white/10 shrink-0">
        <div
          className="grid grid-cols-3 gap-1 p-1 rounded-full bg-white/[0.03] border border-white/10"
          role="tablist"
          aria-label="Secciones de configuración"
        >
          {(
            [
              { id: "general", label: "General", Icon: Sliders },
              { id: "models", label: "Motores IA", Icon: Cpu },
              { id: "sdk", label: "SDK Código", Icon: Code2 },
            ] as const
          ).map(({ id, label, Icon }) => {
            const active = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setActiveTab(id)}
                className={`pressable py-1.5 px-2.5 rounded-full text-xs font-medium flex items-center justify-center gap-1.5 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                  active ? "bg-amber-500/20 text-amber-100" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                <span>{label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Scrollable Body */}
      <form onSubmit={handleApply} id="settings-drawer-form" className="flex-1 overflow-y-auto px-6 py-5 space-y-6">
        {activeTab === "general" && (
          <>
            {/* Theme */}
            <section className="space-y-3">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">Apariencia</h3>
                <p className="text-[11px] text-slate-400 mt-0.5">Ambiente del escenario y las gráficas</p>
              </div>
              <div className="grid grid-cols-2 gap-2.5" role="group" aria-label="Tema de apariencia">
                <button
                  type="button"
                  aria-pressed={theme === "dark"}
                  onClick={() => setTheme("dark")}
                  className={`pressable p-3 rounded-xl border text-xs font-medium flex items-center justify-center gap-2 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                    theme === "dark"
                      ? "border-amber-400/55 bg-amber-500/15 text-white"
                      : "border-white/10 bg-white/[0.02] text-slate-400 hover:text-white"
                  }`}
                >
                  <Moon className="w-4 h-4" aria-hidden="true" /> Teatro Oscuro
                </button>
                <button
                  type="button"
                  aria-pressed={theme === "light"}
                  onClick={() => setTheme("light")}
                  className={`pressable p-3 rounded-xl border text-xs font-medium flex items-center justify-center gap-2 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                    theme === "light"
                      ? "border-amber-400/55 bg-amber-500/15 text-white"
                      : "border-white/10 bg-white/[0.02] text-slate-400 hover:text-white"
                  }`}
                >
                  <Sun className="w-4 h-4" aria-hidden="true" /> Alabastro Claro
                </button>
              </div>
            </section>

            {/* Writing Tone (grouped cleanly near Appearance!) */}
            <section className="pt-5 border-t border-white/10 space-y-3">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Tono de escritura
                </h3>
                <p className="text-[11px] text-slate-400 mt-0.5">
                  Personalidad con la que redactan Ian y los especialistas
                </p>
              </div>
              <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="Tono de escritura">
                {(
                  [
                    ["cercano", "Cercano", "Cálido y humano"],
                    ["equilibrado", "Equilibrado", "Claro y natural"],
                    ["directo", "Directo", "Breve y al grano"],
                  ] as const
                ).map(([val, label, sub]) => (
                  <button
                    key={val}
                    type="button"
                    role="radio"
                    aria-checked={writingTone === val}
                    onClick={() => setWritingTone(val)}
                    className={`pressable py-2.5 px-2.5 rounded-xl border text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                      writingTone === val
                        ? "border-amber-400/55 bg-amber-500/15 text-white"
                        : "border-white/10 bg-white/[0.02] text-slate-400 hover:text-white"
                    }`}
                  >
                    <div className="text-xs font-medium">{label}</div>
                    <div className="text-[10px] text-slate-400 mt-0.5">{sub}</div>
                  </button>
                ))}
              </div>
            </section>

            {/* Voice Policy + TTS */}
            <section className="pt-5 border-t border-white/10 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
                <Volume2 className="w-3.5 h-3.5 text-amber-300" aria-hidden="true" />
                <span>Respuesta por voz (es-ES)</span>
              </div>
              <div className="divide-y divide-white/8 border-y border-white/10" role="radiogroup" aria-label="Política de respuesta por voz">
                {(
                  [
                    {
                      id: "match_input",
                      title: "Solo cuando hablo (Por defecto)",
                      desc: "Escribes → responde en texto. Hablas/Llamada → responde con voz.",
                    },
                    {
                      id: "always",
                      title: "Siempre con voz",
                      desc: "Locuta automáticamente también las respuestas a mensajes escritos.",
                    },
                    {
                      id: "never",
                      title: "Silenciada (Solo texto)",
                      desc: "Desactiva cualquier síntesis de voz en la interfaz.",
                    },
                  ] as const
                ).map((opt) => {
                  const selected = voicePolicy === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      onClick={() => setVoicePolicy(opt.id)}
                      className={`w-full text-left py-2.5 px-3 flex items-start justify-between gap-3 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                        selected ? "bg-amber-500/10" : "hover:bg-white/[0.025]"
                      }`}
                    >
                      <div>
                        <div className={`text-xs font-medium ${selected ? "text-amber-200" : "text-slate-100"}`}>
                          {opt.title}
                        </div>
                        <div className="text-[11px] text-slate-400 mt-0.5">{opt.desc}</div>
                      </div>
                      <span
                        aria-hidden="true"
                        className={`mt-1 w-2.5 h-2.5 rounded-full border shrink-0 ${
                          selected ? "bg-amber-400 border-amber-300" : "border-white/25"
                        }`}
                      />
                    </button>
                  );
                })}
              </div>

              <div className="pt-1 space-y-1.5">
                <div className="flex justify-between text-xs text-slate-300">
                  <label htmlFor="settings-tts-max-chars">Longitud máxima de audio hablado</label>
                  <span className="font-mono-tabular text-amber-300">{ttsMaxChars} car.</span>
                </div>
                <input
                  id="settings-tts-max-chars"
                  type="range"
                  min={150}
                  max={1500}
                  step={50}
                  value={ttsMaxChars}
                  onChange={(e) => setTtsMaxChars(Number(e.target.value))}
                  className="w-full accent-amber-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 rounded"
                />
                <div className="flex justify-between text-[10px] text-slate-500">
                  <span>Titular breve (150)</span>
                  <span>Natural (600)</span>
                  <span>Lectura larga (1500)</span>
                </div>
              </div>
            </section>

            {/* Context Window */}
            <section className="pt-5 border-t border-white/10 space-y-1.5">
              <div className="flex justify-between text-xs text-slate-300">
                <label htmlFor="settings-max-history">Ventana de memoria en el hilo actual</label>
                <span className="font-mono-tabular text-amber-300">{maxHistory} mensajes</span>
              </div>
              <input
                id="settings-max-history"
                type="range"
                min={4}
                max={40}
                step={2}
                value={maxHistory}
                onChange={(e) => setMaxHistory(Number(e.target.value))}
                className="w-full accent-amber-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 rounded"
              />
              <div className="flex justify-between text-[10px] text-slate-500">
                <span>Ligero y rápido (4)</span>
                <span>Recomendado (12)</span>
                <span>Contexto extenso (40)</span>
              </div>
            </section>
          </>
        )}

        {activeTab === "models" && (
          <>
            {/* Bridge health + Clear differentiation between the 2 conversation providers */}
            <section className="space-y-3">
              <div
                className={`px-3.5 py-2.5 rounded-xl border text-xs flex items-center justify-between gap-2 ${
                  bridgeOnline
                    ? "border-emerald-400/30 bg-emerald-500/10 text-emerald-200"
                    : "border-amber-400/30 bg-amber-500/10 text-amber-200"
                }`}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <Terminal className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <div className="min-w-0">
                    <div className="font-medium">
                      Puente local <code className="font-mono">agy</code>:{" "}
                      {bridgeOnline ? "Conectado (Cuenta Pro)" : "Desconectado"}
                    </div>
                    <div className="text-[11px] opacity-85 truncate">
                      {settings?.agy_bridge_status?.message ||
                        "Lanza scripts/start_agy_bridge.ps1 en Windows para usar modelos agy-cli/"}
                    </div>
                  </div>
                </div>
              </div>

              {/* 2 conversational routes explained clearly side-by-side */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11px]">
                <div className="p-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.04] space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-amber-200">
                    <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>Vía 1 · Puente agy (Cuenta Pro)</span>
                  </div>
                  <p className="text-slate-400 leading-relaxed">
                    Modelos <code className="font-mono text-slate-300">agy-cli/...</code>. Usan tu suscripción Pro en
                    tu PC Windows (<strong className="text-slate-200">0€ extra de API</strong>). Requieren puente activo.
                  </p>
                </div>
                <div className="p-3 rounded-xl border border-sky-400/20 bg-sky-500/[0.04] space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-sky-200">
                    <KeyRound className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>Vía 2 · AI Studio (API Key)</span>
                  </div>
                  <p className="text-slate-400 leading-relaxed">
                    Modelos <code className="font-mono text-slate-300">gemini-...</code> directos con tu clave API.
                    Siempre disponibles y muy rápidos (~1–4s en Flash Lite).
                  </p>
                </div>
              </div>
            </section>

            {/* Quick Presets (No emojis, pure lucide icons + explicit path labeling) */}
            <section className="pt-4 border-t border-white/10 space-y-2.5">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Perfiles rápidos de equipo
              </h3>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <button
                  type="button"
                  onClick={() => {
                    const fastMap: Record<string, string> = {};
                    for (const id of Object.keys(ROLE_PROFILES)) {
                      fastMap[id] = "gemini-3.1-flash-lite";
                    }
                    setAgentModels(fastMap);
                  }}
                  className="pressable p-2.5 rounded-xl border border-emerald-400/30 bg-emerald-500/10 hover:bg-emerald-500/15 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400/70"
                >
                  <div className="flex items-center gap-1.5 text-xs font-medium text-emerald-200">
                    <Zap className="w-3.5 h-3.5" aria-hidden="true" /> Flash-Lite
                  </div>
                  <div className="text-[10px] text-slate-400 mt-0.5">Todo vía API · 1–3s</div>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    const cliMap: Record<string, string> = {};
                    for (const id of Object.keys(ROLE_PROFILES)) {
                      cliMap[id] =
                        id === "orchestrator" || id === "engineer"
                          ? "agy-cli/gemini-4-hydrogen-low"
                          : "agy-cli/gemini-4-carbon-low";
                    }
                    setAgentModels(cliMap);
                    setEngineerSdkModel("agy-cli/gemini-4-hydrogen-high");
                  }}
                  className="pressable p-2.5 rounded-xl border border-amber-400/30 bg-amber-500/10 hover:bg-amber-500/15 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                >
                  <div className="flex items-center gap-1.5 text-xs font-medium text-amber-200">
                    <Sparkles className="w-3.5 h-3.5" aria-hidden="true" /> Puente Pro (`agy`)
                  </div>
                  <div className="text-[10px] text-slate-400 mt-0.5">Tu cuota Pro · 0€ API</div>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    const proMap: Record<string, string> = {};
                    for (const id of Object.keys(ROLE_PROFILES)) {
                      proMap[id] =
                        id === "orchestrator" || id === "engineer"
                          ? "gemini-4-hydrogen"
                          : "gemini-3.1-flash-lite";
                    }
                    setAgentModels(proMap);
                    setEngineerSdkModel("gemini-4-hydrogen");
                  }}
                  className="pressable p-2.5 rounded-xl border border-indigo-400/30 bg-indigo-500/10 hover:bg-indigo-500/15 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/70"
                >
                  <div className="flex items-center gap-1.5 text-xs font-medium text-indigo-200">
                    <KeyRound className="w-3.5 h-3.5" aria-hidden="true" /> Híbrido API
                  </div>
                  <div className="text-[10px] text-slate-400 mt-0.5">Hydrogen + Flash-Lite</div>
                </button>
              </div>
            </section>

            {/* Offline bridge warning if any agent targets agy-cli while offline */}
            {!bridgeOnline && anyAgentUsesBridge && (
              <div className="px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-rose-200 flex items-start gap-2">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                <span>
                  Hay agentes asignados a <code className="font-mono">agy-cli/...</code> mientras el puente está
                  desconectado. Enciende <code className="font-mono">scripts/start_agy_bridge.ps1</code> o cámbialos a
                  vía AI Studio.
                </span>
              </div>
            )}

            {/* Per-agent model routing with explicit provider badge */}
            <section className="pt-4 border-t border-white/10 space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Modelo conversacional por agente
              </h3>
              <div className="divide-y divide-white/8 border-y border-white/10">
                {Object.values(ROLE_PROFILES).map((prof) => {
                  const selectId = `agent-model-${prof.id}`;
                  const currentModel =
                    agentModels[prof.id] || settings?.specialist_model || "gemini-3.1-flash-lite";
                  const usesBridge = isAgyBridgeModel(currentModel);
                  return (
                    <div key={prof.id} className="py-2.5 flex flex-wrap sm:flex-nowrap items-center justify-between gap-2.5">
                      <label htmlFor={selectId} className="cursor-pointer min-w-0">
                        <div className="flex items-center gap-2">
                          <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
                          <span
                            className={`text-[9.5px] px-1.5 py-0.5 rounded font-medium ${
                              usesBridge
                                ? "bg-amber-500/15 text-amber-200"
                                : "bg-sky-500/15 text-sky-200"
                            }`}
                          >
                            {usesBridge ? "Puente agy" : "API Key"}
                          </span>
                        </div>
                        {prof.id === "engineer" && (
                          <span className="block text-[10px] text-slate-400 mt-0.5">
                            Chat y decisiones · Para editar código usa «SDK Código»
                          </span>
                        )}
                      </label>

                      <select
                        id={selectId}
                        value={currentModel}
                        onChange={(e) =>
                          setAgentModels((prev) => ({
                            ...prev,
                            [prof.id]: e.target.value,
                          }))
                        }
                        style={{ backgroundColor: "var(--surface-select)" }}
                        className="border border-white/10 rounded-xl px-2.5 py-1.5 text-xs text-slate-200 w-full sm:w-[235px] shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                      >
                        {bridgeModels.length > 0 && (
                          <optgroup label="Puente agy · Cuenta Pro (Sin coste API)">
                            {bridgeModels.map((m) => (
                              <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
                                {m.label}
                              </option>
                            ))}
                          </optgroup>
                        )}
                        <optgroup label="AI Studio · API Directa (GEMINI_API_KEY)">
                          {apiModels.map((m) => (
                            <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
                              {m.label}
                            </option>
                          ))}
                        </optgroup>
                      </select>
                    </div>
                  );
                })}
              </div>
            </section>
          </>
        )}

        {activeTab === "sdk" && (
          <>
            {/* Clear 3-way architectural distinction */}
            <section className="space-y-3">
              <div>
                <h3 className="font-display text-base font-medium text-white">
                  Motor de Ingeniería · Valencia (Código y Auditoría)
                </h3>
                <p className="text-xs text-slate-400 mt-1 leading-relaxed">
                  A diferencia de los modelos conversacionales de la pestaña anterior, este ajuste controla el{" "}
                  <strong className="text-slate-200">sub-motor técnico</strong> con el que Valencia lee, analiza o
                  modifica archivos del repositorio.
                </p>
              </div>

              <div className="divide-y divide-white/8 border-y border-white/10 text-[11px]">
                <div className="py-2.5 flex items-start gap-2.5">
                  <Sparkles className="w-3.5 h-3.5 text-amber-300 shrink-0 mt-0.5" aria-hidden="true" />
                  <div>
                    <span className="font-semibold text-amber-200">Opción A · Puente `agy` Pro (`agy-cli/...`)</span>
                    <p className="text-slate-400">
                      Delega la tarea al CLI Antigravity de tu PC Windows usando tu cuenta Pro (sin consumir API Key ni
                      límite de 20 req/día).
                    </p>
                  </div>
                </div>
                <div className="py-2.5 flex items-start gap-2.5">
                  <Code2 className="w-3.5 h-3.5 text-indigo-300 shrink-0 mt-0.5" aria-hidden="true" />
                  <div>
                    <span className="font-semibold text-indigo-200">
                      Opción B · Antigravity SDK Directo (`gemini-4-hydrogen` / `3.1-pro`)
                    </span>
                    <p className="text-slate-400">
                      Ejecuta el SDK autónomo dentro del servidor usando <code className="font-mono">GEMINI_API_KEY</code>{" "}
                      o <strong className="text-slate-200">Vertex Express</strong> si lo activas abajo.
                    </p>
                  </div>
                </div>
              </div>
            </section>

            {/* Single unified selector + opt-in manual ID toggle (no duplicate field!) */}
            <section className="pt-2 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="engineer-sdk-model" className="text-xs font-medium text-slate-200">
                  Motor de ejecución para Valencia
                </label>
                <span
                  className={`text-[10px] px-2 py-0.5 rounded-full font-medium ${
                    sdkUsesBridge
                      ? "bg-amber-500/15 text-amber-200 border border-amber-400/30"
                      : "bg-indigo-500/15 text-indigo-200 border border-indigo-400/30"
                  }`}
                >
                  {sdkUsesBridge ? "Vía Puente agy (Pro)" : "Vía Antigravity SDK"}
                </span>
              </div>

              {!customSdkInput ? (
                <select
                  id="engineer-sdk-model"
                  value={engineerSdkModel}
                  onChange={(e) => setEngineerSdkModel(e.target.value)}
                  style={{ backgroundColor: "var(--surface-select)" }}
                  className="w-full border border-white/10 rounded-xl px-3 py-2 text-xs text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                >
                  {sdkBridgeModels.length > 0 && (
                    <optgroup label="Puente agy · Cuenta Pro (Host Windows)">
                      {sdkBridgeModels.map((m) => (
                        <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
                          {m.label}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  <optgroup label="Antigravity SDK Directo · API / Vertex">
                    {sdkDirectModels.map((m) => (
                      <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
                        {m.label}
                      </option>
                    ))}
                  </optgroup>
                </select>
              ) : (
                <input
                  id="engineer-sdk-model"
                  type="text"
                  value={engineerSdkModel}
                  onChange={(e) => setEngineerSdkModel(e.target.value)}
                  placeholder="Ej: agy-cli/gemini-4-hydrogen-high o gemini-4-hydrogen"
                  style={{ backgroundColor: "var(--surface-select)" }}
                  className="w-full rounded-xl border border-white/15 px-3 py-2 text-xs font-mono-tabular text-slate-100 placeholder:text-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                />
              )}

              <div className="flex items-center justify-between text-[11px]">
                <button
                  type="button"
                  onClick={() => setCustomSdkInput((v) => !v)}
                  className="text-amber-300 hover:text-amber-200 underline underline-offset-4 focus-visible:outline-none"
                >
                  {customSdkInput ? "Volver al selector guiado" : "Escribir ID de modelo manualmente"}
                </button>
              </div>

              {!bridgeOnline && sdkUsesBridge && (
                <div className="px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-rose-200 flex items-start gap-2">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    El puente <code className="font-mono">agy</code> está apagado en Windows; Valencia fallará al
                    programar hasta que lances <code className="font-mono">scripts/start_agy_bridge.ps1</code>.
                  </span>
                </div>
              )}
            </section>

            {/* Context-aware Vertex Express Switch */}
            <section className="pt-4 border-t border-white/10">
              <div className="flex items-center justify-between gap-4">
                <div className="min-w-0">
                  <div className="text-xs font-medium text-slate-200">Usar Vertex Express (Antigravity SDK)</div>
                  <p className="text-[11px] text-slate-400 mt-0.5 leading-relaxed">
                    {sdkUsesBridge
                      ? "No aplica mientras Valencia use Puente agy (agy-cli/...)."
                      : "Enruta el SDK directo por Vertex Express en lugar de AI Studio."}
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={engineerUseVertex}
                  disabled={sdkUsesBridge}
                  aria-label="Usar Vertex Express para Antigravity SDK"
                  onClick={() => setEngineerUseVertex((v) => !v)}
                  className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 disabled:opacity-40 disabled:cursor-not-allowed ${
                    engineerUseVertex && !sdkUsesBridge
                      ? "bg-violet-500/35 border-violet-400/60"
                      : "bg-white/10 border-white/15"
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform duration-150 ${
                      engineerUseVertex && !sdkUsesBridge ? "translate-x-5" : "translate-x-1"
                    }`}
                  />
                </button>
              </div>
            </section>
          </>
        )}
      </form>

      {/* Sticky Footer with clear dirty indicator & one-click save/discard */}
      <div className="px-6 py-3.5 border-t border-white/10 flex items-center justify-between gap-3 shrink-0 bg-white/[0.015]">
        <div className="text-[11px] flex items-center gap-2 min-w-0">
          {savedFeedback ? (
            <span className="inline-flex items-center gap-1.5 text-emerald-300 font-medium">
              <Check className="w-3.5 h-3.5" aria-hidden="true" /> Guardado
            </span>
          ) : isDirty ? (
            <span className="inline-flex items-center gap-1.5 text-amber-300">
              <span aria-hidden="true" className="w-1.5 h-1.5 rounded-full bg-amber-400" /> Cambios sin guardar
            </span>
          ) : (
            <span className="text-slate-500">Al día</span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {isDirty && (
            <button
              type="button"
              onClick={() => syncFromSettings(settings)}
              disabled={saving}
              className="pressable px-3 py-1.5 rounded-xl border border-white/10 text-xs text-slate-300 hover:text-white hover:bg-white/5 inline-flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
            >
              <RotateCcw className="w-3 h-3" aria-hidden="true" /> Descartar
            </button>
          )}
          <button
            type="submit"
            form="settings-drawer-form"
            disabled={saving || (!isDirty && !savedFeedback)}
            aria-live="polite"
            className="pressable px-4 py-2 rounded-xl bg-amber-500/25 hover:bg-amber-500/35 border border-amber-400/45 text-white text-xs font-semibold inline-flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 disabled:opacity-45 disabled:cursor-not-allowed"
          >
            {saving ? "Guardando…" : "Guardar"}
          </button>
        </div>
      </div>
    </DrawerShell>
  );
};
