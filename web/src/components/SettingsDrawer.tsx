import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Code2,
  Cpu,
  KeyRound,
  Moon,
  RefreshCw,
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
import type {
  AgyUsageBucket,
  ModelCatalogOption,
  RuntimeSettingsResponse,
  ThemeMode,
  ThinkingLevelOption,
  VoiceReplyPolicy,
  WritingTone,
} from "../types";
import { ROLE_PROFILES } from "./IanFace";
import { useAgentLife, type AgentLifeMode } from "../utils/agentLife";
import { AgentTitle } from "./AgentTitle";
import { DrawerShell } from "./uiMotion";
import { TravelerProfileCard } from "./TravelerProfileCard";
import { PushToggle } from "./PushToggle";

interface SettingsDrawerProps {
  open: boolean;
  settings: RuntimeSettingsResponse | null;
  onSave: (patch: Partial<RuntimeSettingsResponse>) => Promise<void>;
  onRefreshQuotas?: () => Promise<void>;
  onClose: () => void;
}

type SettingsTab = "general" | "models" | "sdk";

const DEFAULT_THINKING_OPTIONS: ThinkingLevelOption[] = [
  { id: "auto", label: "Auto (según modelo)", short_label: "Auto" },
  { id: "none", label: "Sin razonamiento (none)", short_label: "Off" },
  { id: "low", label: "Bajo (low)", short_label: "Low" },
  { id: "medium", label: "Medio (medium)", short_label: "Med" },
  { id: "high", label: "Alto (high)", short_label: "High" },
  { id: "xhigh", label: "Muy alto (xhigh)", short_label: "XHigh" },
  { id: "max", label: "Máximo (max)", short_label: "Max" },
];

function isAgyBridgeModel(modelId: string | undefined): boolean {
  const clean = (modelId || "").trim().toLowerCase();
  return clean.startsWith("agy-cli/") || clean === "agy-cli";
}

function isClaudeModel(modelId: string | undefined): boolean {
  return (modelId || "").trim().toLowerCase().includes("claude");
}

function formatResetCountdown(isoStr: string): string {
  if (!isoStr) return "";
  const ts = Date.parse(isoStr);
  if (Number.isNaN(ts)) return isoStr;
  const diffMs = ts - Date.now();
  if (diffMs <= 0) return "reinicio inminente";
  const mins = Math.round(diffMs / 60000);
  if (mins < 60) return `reinicio en ${mins}m`;
  const hrs = Math.floor(mins / 60);
  const remM = mins % 60;
  if (hrs < 24) return `reinicio en ${hrs}h ${remM}m`;
  const days = Math.floor(hrs / 24);
  return `reinicio en ${days}d ${hrs % 24}h`;
}

function sameModelsMap(a: Record<string, string>, b: Record<string, string>, defaultVal = ""): boolean {
  const keys = Array.from(new Set([...Object.keys(a), ...Object.keys(b)]));
  return keys.every((k) => (a[k] || defaultVal) === (b[k] || defaultVal));
}

export const SettingsDrawer: React.FC<SettingsDrawerProps> = ({
  open,
  settings,
  onSave,
  onRefreshQuotas,
  onClose,
}) => {
  const [activeTab, setActiveTab] = useState<SettingsTab>("general");
  const [theme, setTheme] = useState<ThemeMode>("dark");
  const [voicePolicy, setVoicePolicy] = useState<VoiceReplyPolicy>("match_input");
  const [writingTone, setWritingTone] = useState<WritingTone>("cercano");
  const [maxHistory, setMaxHistory] = useState(12);
  const [maxToolIterations, setMaxToolIterations] = useState(24);
  const [ttsMaxChars, setTtsMaxChars] = useState(600);
  const [agentModels, setAgentModels] = useState<Record<string, string>>({});
  const [agentThinkingLevels, setAgentThinkingLevels] = useState<Record<string, string>>({});
  const [engineerSdkModel, setEngineerSdkModel] = useState("gemini-4-hydrogen");
  const [engineerSdkEffort, setEngineerSdkEffort] = useState("auto");
  const [engineerUseVertex, setEngineerUseVertex] = useState(false);
  const [groqApiKeyInput, setGroqApiKeyInput] = useState("");
  const [openrouterApiKeyInput, setOpenrouterApiKeyInput] = useState("");
  const [customSdkInput, setCustomSdkInput] = useState(false);
  const [saving, setSaving] = useState(false);
  const [refreshingQuotas, setRefreshingQuotas] = useState(false);
  const [savedFeedback, setSavedFeedback] = useState(false);
  const savedTimerRef = useRef<number | null>(null);

  const syncFromSettings = (s: RuntimeSettingsResponse | null) => {
    if (!s) return;
    setTheme(s.theme);
    setVoicePolicy(s.voice_reply_policy);
    setWritingTone((s.writing_tone as WritingTone) || "cercano");
    setMaxHistory(s.max_history_messages);
    setMaxToolIterations(s.max_tool_iterations ?? 24);
    setTtsMaxChars(s.tts_max_chars);
    setAgentModels(s.agent_models || {});
    setAgentThinkingLevels(s.agent_thinking_levels || {});
    const sdkModel = s.engineer_sdk_model || "gemini-4-hydrogen";
    setEngineerSdkModel(sdkModel);
    setEngineerSdkEffort(s.engineer_sdk_effort || "auto");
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
      maxToolIterations !== (settings.max_tool_iterations ?? 24) ||
      ttsMaxChars !== settings.tts_max_chars ||
      engineerSdkModel !== (settings.engineer_sdk_model || "gemini-4-hydrogen") ||
      engineerSdkEffort !== (settings.engineer_sdk_effort || "auto") ||
      engineerUseVertex !== Boolean(settings.engineer_use_vertex) ||
      Boolean(groqApiKeyInput.trim()) ||
      Boolean(openrouterApiKeyInput.trim()) ||
      !sameModelsMap(agentModels, settings.agent_models || {}) ||
      !sameModelsMap(agentThinkingLevels, settings.agent_thinking_levels || {}, "auto")
    );
  }, [
    settings,
    theme,
    voicePolicy,
    writingTone,
    maxHistory,
    ttsMaxChars,
    engineerSdkModel,
    engineerSdkEffort,
    engineerUseVertex,
    groqApiKeyInput,
    openrouterApiKeyInput,
    agentModels,
    agentThinkingLevels,
  ]);

  const bridgeGeminiModels = useMemo(
    () => (settings?.available_models || []).filter((m) => isAgyBridgeModel(m.id) && !isClaudeModel(m.id)),
    [settings?.available_models],
  );
  const bridgeClaudeModels = useMemo(
    () => (settings?.available_models || []).filter((m) => isAgyBridgeModel(m.id) && isClaudeModel(m.id)),
    [settings?.available_models],
  );
  const apiModels = useMemo(
    () => (settings?.available_models || []).filter((m) => !isAgyBridgeModel(m.id)),
    [settings?.available_models],
  );
  const sdkBridgeGeminiModels = useMemo(
    () =>
      (settings?.available_sdk_models || settings?.available_models || []).filter(
        (m) => isAgyBridgeModel(m.id) && !isClaudeModel(m.id),
      ),
    [settings?.available_sdk_models, settings?.available_models],
  );
  const sdkBridgeClaudeModels = useMemo(
    () =>
      (settings?.available_sdk_models || settings?.available_models || []).filter(
        (m) => isAgyBridgeModel(m.id) && isClaudeModel(m.id),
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

  const claude5hExhausted = useMemo(() => {
    const groups = settings?.agy_usage?.groups || [];
    for (const grp of groups) {
      if (!grp.name.toLowerCase().includes("claude")) continue;
      const b5 = grp.buckets.find((b) => b.window === "5h");
      if (b5 && b5.remaining_pct <= 0) return b5;
    }
    return null;
  }, [settings?.agy_usage]);

  const anyAgentUsesClaude = useMemo(
    () => Object.values(agentModels).some((m) => isClaudeModel(m)) || isClaudeModel(engineerSdkModel),
    [agentModels, engineerSdkModel],
  );

  const handleRefreshQuotas = async () => {
    if (!onRefreshQuotas) return;
    setRefreshingQuotas(true);
    try {
      await onRefreshQuotas();
    } finally {
      setRefreshingQuotas(false);
    }
  };

  const renderGroupedOptions = (
    gemList: ModelCatalogOption[],
    claudeList: ModelCatalogOption[],
    directList: ModelCatalogOption[],
    directGroupLabel: string,
  ) => (
    <>
      {gemList.length > 0 && (
        <optgroup label="Puente agy · Gemini 4 Pro (Sin coste API)">
          {gemList.map((m) => (
            <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
              {m.label}
            </option>
          ))}
        </optgroup>
      )}
      {claudeList.length > 0 && (
        <optgroup label="Puente agy · Claude 5.5 Pro (Sin coste API)">
          {claudeList.map((m) => (
            <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
              {m.label}
            </option>
          ))}
        </optgroup>
      )}
      <optgroup label={directGroupLabel}>
        {directList.map((m) => (
          <option key={m.id} value={m.id} style={{ backgroundColor: "var(--surface-select)" }}>
            {m.label}
          </option>
        ))}
      </optgroup>
    </>
  );

  const renderBucketBar = (bucket: AgyUsageBucket) => {
    const rem = Math.max(0, Math.min(100, bucket.remaining_pct));
    const used = Math.max(0, Math.min(100, bucket.used_pct));
    const empty = rem <= 0;
    const low = rem > 0 && rem <= 25;
    const barColor = empty ? "bg-rose-400" : low ? "bg-amber-400" : "bg-emerald-400";
    return (
      <div key={bucket.id} className="space-y-1">
        <div className="flex items-center justify-between gap-2 text-[11px]">
          <span className="text-slate-300 font-medium">
            {bucket.window === "5h" ? "Ventana 5h" : "Cupo semanal"}
          </span>
          <span className="font-mono-tabular text-[10.5px]">
            <strong className={empty ? "text-rose-300" : "text-slate-100"}>Queda {rem}%</strong>
            <span className="text-slate-400"> · Gastado {used}%</span>
          </span>
        </div>
        <div className="h-1.5 rounded-full bg-white/10 overflow-hidden">
          <div className={`h-full rounded-full ${barColor}`} style={{ width: `${rem}%` }} />
        </div>
        {bucket.reset_time && (
          <div className="text-[10px] text-slate-500">{formatResetCountdown(bucket.reset_time)}</div>
        )}
      </div>
    );
  };

  const bridgeOnline = Boolean(
    settings?.agy_bridge_status?.reachable && settings?.agy_bridge_status?.agy_installed,
  );
  const anyAgentUsesBridge = useMemo(
    () => Object.values(agentModels).some((m) => isAgyBridgeModel(m)),
    [agentModels],
  );
  const sdkUsesBridge = isAgyBridgeModel(engineerSdkModel);

  const thinkingOptions = useMemo(
    () =>
      settings?.available_thinking_levels && settings.available_thinking_levels.length > 0
        ? settings.available_thinking_levels
        : DEFAULT_THINKING_OPTIONS,
    [settings?.available_thinking_levels],
  );

  const handleApply = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setSaving(true);
    try {
      const patchPayload: Partial<RuntimeSettingsResponse> = {
        theme,
        voice_reply_policy: voicePolicy,
        writing_tone: writingTone,
        max_history_messages: maxHistory,
        max_tool_iterations: maxToolIterations,
        tts_max_chars: ttsMaxChars,
        agent_models: agentModels,
        agent_thinking_levels: agentThinkingLevels,
        engineer_sdk_model: engineerSdkModel,
        engineer_sdk_effort: engineerSdkEffort,
        engineer_use_vertex: engineerUseVertex,
      };
      if (groqApiKeyInput.trim()) patchPayload.groq_api_key = groqApiKeyInput.trim();
      if (openrouterApiKeyInput.trim()) patchPayload.openrouter_api_key = openrouterApiKeyInput.trim();
      await onSave(patchPayload);
      setGroqApiKeyInput("");
      setOpenrouterApiKeyInput("");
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
            <PushToggle />

            {/* Theme */}
            <section className="pt-5 border-t border-white/10 space-y-3">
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

            {/* Agentes vivos (preferencia local del navegador, se aplica al instante) */}
            <AgentLifeSection />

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

            {/* Traveler profile for Elias (own save button; Enter must not submit the settings form) */}
            <section
              className="pt-5 border-t border-white/10"
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.target as HTMLElement).tagName === "INPUT") e.preventDefault();
              }}
            >
              <TravelerProfileCard />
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

              <div className="pt-3 space-y-1.5">
                <div className="flex justify-between text-xs text-slate-300">
                  <label htmlFor="settings-max-tool-iterations">Pasos máximos de herramienta por consulta</label>
                  <span className="font-mono-tabular text-amber-300">{maxToolIterations} pasos</span>
                </div>
                <input
                  id="settings-max-tool-iterations"
                  type="range"
                  min={6}
                  max={60}
                  step={2}
                  value={maxToolIterations}
                  onChange={(e) => setMaxToolIterations(Number(e.target.value))}
                  className="w-full accent-amber-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 rounded"
                />
                <div className="flex justify-between text-[10px] text-slate-500">
                  <span>Corto (6)</span>
                  <span>Recomendado (24)</span>
                  <span>Profundo sin cortes (60)</span>
                </div>
              </div>
            </section>
          </>
        )}

        {activeTab === "models" && (
          <>
            {/* Bridge health + Live Quotas (% spent vs remaining) */}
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
                {onRefreshQuotas && (
                  <button
                    type="button"
                    onClick={handleRefreshQuotas}
                    disabled={refreshingQuotas}
                    aria-label="Actualizar cuotas"
                    title="Actualizar cuotas reales"
                    className="pressable p-1.5 rounded-lg border border-white/15 bg-white/5 hover:bg-white/10 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                  >
                    <RefreshCw
                      className={`w-3.5 h-3.5 ${refreshingQuotas ? "animate-spin" : ""}`}
                      aria-hidden="true"
                    />
                  </button>
                )}
              </div>

              {/* Live Quotas Grid: Agy Pro Groups + AI Studio Daily */}
              <div className="space-y-2.5 pt-1">
                {settings?.agy_usage?.groups && settings.agy_usage.groups.length > 0 ? (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    {settings.agy_usage.groups.map((grp) => (
                      <div key={grp.name} className="p-3 rounded-xl border border-white/10 bg-white/[0.02] space-y-2.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-amber-200">
                          {grp.name}
                        </div>
                        <div className="space-y-2">{grp.buckets.map(renderBucketBar)}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  settings?.agy_usage?.message && (
                    <div className="px-3 py-2 rounded-xl border border-white/10 bg-white/[0.02] text-[11px] text-slate-400">
                      Cuotas <code className="font-mono">agy Pro</code>: {settings.agy_usage.message}
                    </div>
                  )
                )}

                {settings?.live_quota && (
                  <div className="p-3 rounded-xl border border-emerald-400/25 bg-emerald-500/[0.05] space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                      <div className="flex items-center gap-1.5 font-semibold text-emerald-200">
                        <Zap className="w-3.5 h-3.5" aria-hidden="true" />
                        <span>
                          Salud &amp; Cuota en vivo · Óptimo ahora:{" "}
                          <code className="font-mono text-white">{settings.live_quota.recommended_model}</code>
                        </span>
                      </div>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${
                          settings.live_quota.under_pressure
                            ? "bg-amber-500/20 text-amber-200 border border-amber-400/35"
                            : "bg-emerald-500/20 text-emerald-200 border border-emerald-400/35"
                        }`}
                      >
                        {settings.live_quota.under_pressure
                          ? "Presión API (fallback activo)"
                          : `${settings.live_quota.healthy_free_count} gratuitos sanos`}
                      </span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 max-h-44 overflow-y-auto pr-0.5">
                      {settings.live_quota.models
                        .filter((m) => m.status !== "unconfigured")
                        .map((m) => {
                          const dotCls =
                            m.status === "healthy"
                              ? "bg-emerald-400"
                              : m.status === "rpm_cooldown" || m.status === "overloaded_503"
                                ? "bg-amber-400"
                                : "bg-rose-400";
                          const stLabel =
                            m.status === "healthy"
                              ? "OK"
                              : m.status === "rpm_cooldown"
                                ? `RPM ${m.cooldown_remaining_sec}s`
                                : m.status === "overloaded_503"
                                  ? `503 ${m.cooldown_remaining_sec}s`
                                  : m.status === "daily_exhausted"
                                    ? "Cuota día 0"
                                    : "404";
                          return (
                            <div
                              key={m.id}
                              className="px-2.5 py-1.5 rounded-lg bg-black/20 border border-white/8 flex items-center justify-between gap-2 text-[10.5px]"
                              title={m.last_error || m.quota_note}
                            >
                              <div className="flex items-center gap-1.5 min-w-0">
                                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dotCls}`} />
                                <span className="truncate text-slate-200 font-medium">{m.label}</span>
                              </div>
                              <span className="font-mono-tabular text-[10px] text-slate-400 shrink-0">
                                {stLabel} · {m.calls_today}
                              </span>
                            </div>
                          );
                        })}
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1.5 border-t border-white/10">
                      <div className="space-y-1">
                        <label className="text-[10.5px] text-slate-300 flex items-center justify-between">
                          <span>Groq API Key (Gratis ~1k-14k/día)</span>
                          <span className="text-[10px] text-slate-400">
                            {settings.groq_configured ? `✓ ${settings.groq_key_hint}` : "No configurada"}
                          </span>
                        </label>
                        <input
                          type="password"
                          autoComplete="off"
                          value={groqApiKeyInput}
                          onChange={(e) => setGroqApiKeyInput(e.target.value)}
                          placeholder={settings.groq_configured ? "Cambiar gsk_…" : "Pega tu gsk_… gratis"}
                          className="w-full rounded-lg bg-white/5 border border-white/15 px-2.5 py-1.5 text-[11px] text-slate-100 placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400/60"
                        />
                      </div>
                      <div className="space-y-1">
                        <label className="text-[10.5px] text-slate-300 flex items-center justify-between">
                          <span>OpenRouter Key (:free $0 / barato)</span>
                          <span className="text-[10px] text-slate-400">
                            {settings.openrouter_configured ? `✓ ${settings.openrouter_key_hint}` : "No configurada"}
                          </span>
                        </label>
                        <input
                          type="password"
                          autoComplete="off"
                          value={openrouterApiKeyInput}
                          onChange={(e) => setOpenrouterApiKeyInput(e.target.value)}
                          placeholder={settings.openrouter_configured ? "Cambiar sk-or-…" : "Pega tu sk-or-…"}
                          className="w-full rounded-lg bg-white/5 border border-white/15 px-2.5 py-1.5 text-[11px] text-slate-100 placeholder-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
                        />
                      </div>
                    </div>
                  </div>
                )}

                {settings?.api_quota_summary && (
                  <div className="p-3 rounded-xl border border-sky-400/20 bg-sky-500/[0.04] space-y-1.5">
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="font-semibold text-sky-200">
                        AI Studio · Hydrogen Free Tier ({settings.api_quota_summary.hydrogen_daily_limit}/día)
                      </span>
                      <span className="font-mono-tabular text-[10.5px]">
                        <strong className="text-slate-100">
                          Queda {settings.api_quota_summary.hydrogen_remaining_pct}% (
                          {settings.api_quota_summary.hydrogen_remaining_today}/
                          {settings.api_quota_summary.hydrogen_daily_limit})
                        </strong>
                        <span className="text-slate-400">
                          {" "}
                          · Gastado {settings.api_quota_summary.hydrogen_used_pct}% (
                          {settings.api_quota_summary.hydrogen_used_today} hoy)
                        </span>
                      </span>
                    </div>
                    <div className="h-1.5 rounded-full bg-white/10 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-sky-400"
                        style={{ width: `${settings.api_quota_summary.hydrogen_remaining_pct}%` }}
                      />
                    </div>
                  </div>
                )}
              </div>

              {claude5hExhausted && anyAgentUsesClaude && (
                <div className="px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-rose-200 flex items-start gap-2">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    Tu cupo de 5 horas para <strong>Claude 5.5</strong> está al <strong>0%</strong> (
                    {formatResetCountdown(claude5hExhausted.reset_time)}). Mientras tanto usa Gemini 4 Pro o Flash-Lite.
                  </span>
                </div>
              )}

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
                      fastMap[id] = "auto";
                    }
                    setAgentModels(fastMap);
                  }}
                  className="pressable p-2.5 rounded-xl border border-emerald-400/30 bg-emerald-500/10 hover:bg-emerald-500/15 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400/70"
                >
                  <div className="flex items-center gap-1.5 text-xs font-medium text-emerald-200">
                    <Zap className="w-3.5 h-3.5" aria-hidden="true" /> Auto Gratis/Barato
                  </div>
                  <div className="text-[10px] text-slate-400 mt-0.5">Elige cuota viva solo</div>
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

            {/* Per-agent model routing + Thinking Level */}
            <section className="pt-4 border-t border-white/10 space-y-2">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Modelo y Thinking Level por agente
                </h3>
                <span className="text-[10.5px] text-slate-500">
                  «Auto» sigue el sufijo (-low/-high)
                </span>
              </div>
              <div className="divide-y divide-white/8 border-y border-white/10">
                {Object.values(ROLE_PROFILES).map((prof) => {
                  const selectId = `agent-model-${prof.id}`;
                  const thinkId = `agent-thinking-${prof.id}`;
                  const currentModel =
                    agentModels[prof.id] || settings?.specialist_model || "gemini-3.1-flash-lite";
                  const currentThinking = agentThinkingLevels[prof.id] || "auto";
                  const usesBridge = isAgyBridgeModel(currentModel);
                  const thinkingOverridden = currentThinking !== "auto";
                  return (
                    <div key={prof.id} className="py-2.5 flex flex-wrap sm:flex-nowrap items-center justify-between gap-2">
                      <label htmlFor={selectId} className="cursor-pointer min-w-0">
                        <div className="flex items-center gap-2">
                          <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
                          <span
                            className={`text-[9.5px] px-1.5 py-0.5 rounded font-medium shrink-0 ${
                              usesBridge
                                ? isClaudeModel(currentModel)
                                  ? "bg-indigo-500/15 text-indigo-200"
                                  : "bg-amber-500/15 text-amber-200"
                                : "bg-sky-500/15 text-sky-200"
                            }`}
                          >
                            {usesBridge ? (isClaudeModel(currentModel) ? "agy · Claude" : "agy · Gemini") : "API Key"}
                          </span>
                        </div>
                        {prof.id === "engineer" && (
                          <span className="block text-[10px] text-slate-400 mt-0.5">
                            Chat y decisiones · Código usa «SDK Código»
                          </span>
                        )}
                      </label>

                      <div className="flex items-center gap-1.5 w-full sm:w-auto shrink-0">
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
                          className="border border-white/10 rounded-xl px-2.5 py-1.5 text-xs text-slate-200 min-w-0 flex-1 sm:flex-none sm:w-[205px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                        >
                          {renderGroupedOptions(
                            bridgeGeminiModels,
                            bridgeClaudeModels,
                            apiModels,
                            "AI Studio · API Directa (GEMINI_API_KEY)",
                          )}
                        </select>

                        <select
                          id={thinkId}
                          aria-label={`Thinking level de ${prof.name}`}
                          title="Nivel de razonamiento (--effort en Puente agy o thinking_budget en AI Studio)"
                          value={currentThinking}
                          onChange={(e) =>
                            setAgentThinkingLevels((prev) => ({
                              ...prev,
                              [prof.id]: e.target.value,
                            }))
                          }
                          style={{ backgroundColor: "var(--surface-select)" }}
                          className={`border rounded-xl px-2 py-1.5 text-[11px] font-medium w-[84px] shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                            thinkingOverridden
                              ? "border-amber-400/45 text-amber-200"
                              : "border-white/10 text-slate-300"
                          }`}
                        >
                          {thinkingOptions.map((opt) => (
                            <option key={opt.id} value={opt.id} style={{ backgroundColor: "var(--surface-select)" }}>
                              {opt.short_label || opt.label}
                            </option>
                          ))}
                        </select>
                      </div>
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
                  {renderGroupedOptions(
                    sdkBridgeGeminiModels,
                    sdkBridgeClaudeModels,
                    sdkDirectModels,
                    "Antigravity SDK Directo · API / Vertex",
                  )}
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

              {/* SDK Thinking Level / Effort segmented selector */}
              <div className="pt-2 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-slate-200">Thinking Level · SDK (Valencia)</span>
                  <span className="text-[10.5px] text-slate-400">
                    {engineerSdkEffort === "auto"
                      ? "Auto según sufijo del modelo"
                      : `Forzado a «${engineerSdkEffort}»`}
                  </span>
                </div>
                <div className="grid grid-cols-4 sm:grid-cols-7 gap-1.5">
                  {thinkingOptions.map((opt) => {
                    const active = engineerSdkEffort === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setEngineerSdkEffort(opt.id)}
                        title={opt.label}
                        className={`pressable px-2 py-1.5 rounded-lg border text-[11px] font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                          active
                            ? "border-amber-400/60 bg-amber-500/15 text-amber-200"
                            : "border-white/10 bg-white/[0.02] text-slate-300 hover:bg-white/[0.05]"
                        }`}
                      >
                        {opt.short_label || opt.id}
                      </button>
                    );
                  })}
                </div>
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

const AGENT_LIFE_OPTIONS: Array<{ id: AgentLifeMode; label: string; hint: string }> = [
  { id: "off", label: "Quietos", hint: "Caras estáticas, sin animación" },
  { id: "subtle", label: "Sutil", hint: "Respiran, miran y muestran su herramienta" },
  { id: "free", label: "Libres", hint: "Al delegar, salen a volar por los márgenes del chat" },
];

const AgentLifeSection: React.FC = () => {
  const { mode, setMode, reducedMotion } = useAgentLife();
  return (
    <section className="pt-5 border-t border-white/10 space-y-3">
      <div>
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">Agentes vivos</h3>
        <p className="text-[11px] text-slate-400 mt-0.5">
          Cuánto se mueven los agentes en pantalla. Se guarda en este navegador y se aplica al momento.
        </p>
      </div>
      <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="Animación de los agentes">
        {AGENT_LIFE_OPTIONS.map((opt) => (
          <button
            key={opt.id}
            type="button"
            role="radio"
            aria-checked={mode === opt.id}
            title={opt.hint}
            onClick={() => setMode(opt.id)}
            className={`pressable p-2.5 rounded-xl border text-xs font-medium flex flex-col items-center gap-0.5 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
              mode === opt.id
                ? "border-amber-400/55 bg-amber-500/15 text-white"
                : "border-white/10 bg-white/[0.02] text-slate-400 hover:text-white"
            }`}
          >
            <span>{opt.label}</span>
            <span className="text-[10px] font-normal text-slate-400 text-center leading-tight">{opt.hint}</span>
          </button>
        ))}
      </div>
      {reducedMotion && (
        <p className="text-[11px] text-amber-200/80">
          Tu sistema pide reducir movimiento: los agentes se quedan quietos aunque elijas otra opción.
        </p>
      )}
    </section>
  );
};
