import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Code2,
  Cpu,
  KeyRound,
  MessageSquareText,
  Moon,
  RefreshCw,
  RotateCcw,
  Settings as SettingsIcon,
  Sliders,
  Sparkles,
  Sun,
  Terminal,
  Volume2,
  Wand2,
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
import { EMPTY_TRAVELER_PROFILE, type TravelerProfile, type TravelerProfileResponse } from "../types/browser";
import { ROLE_PROFILES } from "./IanFace";
import { useAgentLife, type AgentLifeMode } from "../utils/agentLife";
import { AgentTitle } from "./AgentTitle";
import { DrawerShell } from "./uiMotion";
import { PushToggle } from "./PushToggle";
import { Button, DrawerHeader, SectionLabel, Segmented } from "./ui/kit";
import { OptionCard, SettingsSection } from "./settings/OptionCard";
import { TravelerProfileFields } from "./settings/TravelerProfileFields";
import { useFocusDialogPanel } from "./agents/focusPanel";
import { agentColor, thinkingLabel } from "../utils/agents";
import { fmtNumber } from "../utils/format";

interface SettingsDrawerProps {
  open: boolean;
  settings: RuntimeSettingsResponse | null;
  onSave: (patch: Partial<RuntimeSettingsResponse>) => Promise<void>;
  onRefreshQuotas?: () => Promise<void>;
  onClose: () => void;
}

type SettingsTab = "general" | "models" | "sdk";

const DEFAULT_THINKING_OPTIONS: ThinkingLevelOption[] = ["auto", "none", "low", "medium", "high", "xhigh", "max"].map((id) => ({
  id,
  label: thinkingLabel(id),
  short_label: thinkingLabel(id),
}));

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
  if (diffMs <= 0) return "se reinicia enseguida";
  const mins = Math.round(diffMs / 60000);
  if (mins < 60) return `se reinicia en ${mins} min`;
  const hrs = Math.floor(mins / 60);
  const remM = mins % 60;
  if (hrs < 24) return `se reinicia en ${hrs} h ${remM} min`;
  const days = Math.floor(hrs / 24);
  return `se reinicia en ${days} d ${hrs % 24} h`;
}

function sameModelsMap(a: Record<string, string>, b: Record<string, string>, defaultVal = ""): boolean {
  const keys = Array.from(new Set([...Object.keys(a), ...Object.keys(b)]));
  return keys.every((k) => (a[k] || defaultVal) === (b[k] || defaultVal));
}

type SettingsTabDef = { id: SettingsTab; label: string; icon: React.ComponentType<{ className?: string }> };
const TABS: SettingsTabDef[] = [
  { id: "general", label: "General", icon: Sliders },
  { id: "models", label: "Modelos de IA", icon: Cpu },
  { id: "sdk", label: "Motor de código", icon: Code2 },
];

/** Everything saved with «Guardar» (appearance is applied and saved on its own, instantly). */
interface FormState {
  voicePolicy: VoiceReplyPolicy;
  writingTone: WritingTone;
  maxHistory: number;
  maxToolIterations: number;
  ttsMaxChars: number;
  agentModels: Record<string, string>;
  agentThinkingLevels: Record<string, string>;
  engineerSdkModel: string;
  engineerSdkEffort: string;
  engineerUseVertex: boolean;
}

function formFromSettings(s: RuntimeSettingsResponse): FormState {
  return {
    voicePolicy: s.voice_reply_policy,
    writingTone: (s.writing_tone as WritingTone) || "cercano",
    maxHistory: s.max_history_messages,
    maxToolIterations: s.max_tool_iterations ?? 24,
    ttsMaxChars: s.tts_max_chars,
    agentModels: s.agent_models || {},
    agentThinkingLevels: s.agent_thinking_levels || {},
    engineerSdkModel: s.engineer_sdk_model || "gemini-4-hydrogen",
    engineerSdkEffort: s.engineer_sdk_effort || "auto",
    engineerUseVertex: Boolean(s.engineer_use_vertex),
  };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

function applyThemeToDocument(theme: ThemeMode) {
  document.documentElement.setAttribute("data-theme", theme);
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (meta) meta.content = theme === "light" ? "#f7f4ee" : "#100f14";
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
  const [saveError, setSaveError] = useState("");
  const [refreshingQuotas, setRefreshingQuotas] = useState(false);
  const [savedFeedback, setSavedFeedback] = useState(false);
  const [appearanceSaved, setAppearanceSaved] = useState(false);
  const savedTimerRef = useRef<number | null>(null);
  const anchorRef = useRef<HTMLDivElement | null>(null);
  useFocusDialogPanel(open, anchorRef);

  // Elias's traveler profile: loaded once per opening, saved with the same «Guardar».
  const [traveler, setTraveler] = useState<TravelerProfile>(EMPTY_TRAVELER_PROFILE);
  const [travelerBase, setTravelerBase] = useState<TravelerProfile>(EMPTY_TRAVELER_PROFILE);
  const [travelerLoading, setTravelerLoading] = useState(false);
  const [travelerError, setTravelerError] = useState<string | null>(null);
  const travelerDirty = !same(traveler, travelerBase);

  const loadTraveler = useCallback(async () => {
    setTravelerLoading(true);
    setTravelerError(null);
    try {
      const res = await fetch("/api/browser/profile");
      const data = (await res.json().catch(() => ({}))) as Partial<TravelerProfileResponse>;
      if (!res.ok) throw new Error();
      const p = { ...EMPTY_TRAVELER_PROFILE, ...(data.profile || {}) };
      setTraveler(p);
      setTravelerBase(p);
    } catch {
      setTravelerError("No he podido cargar el perfil de viajero.");
    } finally {
      setTravelerLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) void loadTraveler();
  }, [open, loadTraveler]);

  const current: FormState = {
    voicePolicy,
    writingTone,
    maxHistory,
    maxToolIterations,
    ttsMaxChars,
    agentModels,
    agentThinkingLevels,
    engineerSdkModel,
    engineerSdkEffort,
    engineerUseVertex,
  };

  const applyForm = (f: FormState, only?: (k: keyof FormState) => boolean) => {
    const take = (k: keyof FormState) => !only || only(k);
    if (take("voicePolicy")) setVoicePolicy(f.voicePolicy);
    if (take("writingTone")) setWritingTone(f.writingTone);
    if (take("maxHistory")) setMaxHistory(f.maxHistory);
    if (take("maxToolIterations")) setMaxToolIterations(f.maxToolIterations);
    if (take("ttsMaxChars")) setTtsMaxChars(f.ttsMaxChars);
    if (take("agentModels")) setAgentModels(f.agentModels);
    if (take("agentThinkingLevels")) setAgentThinkingLevels(f.agentThinkingLevels);
    if (take("engineerSdkModel")) {
      setEngineerSdkModel(f.engineerSdkModel);
      const knownSdk = (settings?.available_sdk_models || settings?.available_models || []).some((m) => m.id === f.engineerSdkModel);
      setCustomSdkInput(!knownSdk);
    }
    if (take("engineerSdkEffort")) setEngineerSdkEffort(f.engineerSdkEffort);
    if (take("engineerUseVertex")) setEngineerUseVertex(f.engineerUseVertex);
  };

  // Appearance: applied to the page at once and saved shortly after (debounced), no «Guardar» needed.
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const onSaveRef = useRef(onSave);
  onSaveRef.current = onSave;
  const pendingThemeRef = useRef<ThemeMode | null>(null);
  const themeTimerRef = useRef<number | null>(null);
  const appearanceTimerRef = useRef<number | null>(null);

  const flushTheme = useCallback(async () => {
    if (themeTimerRef.current) window.clearTimeout(themeTimerRef.current);
    themeTimerRef.current = null;
    const t = pendingThemeRef.current;
    if (!t) return;
    try {
      if (settingsRef.current?.theme !== t) await onSaveRef.current({ theme: t });
      setAppearanceSaved(true);
      if (appearanceTimerRef.current) window.clearTimeout(appearanceTimerRef.current);
      appearanceTimerRef.current = window.setTimeout(() => setAppearanceSaved(false), 1600);
    } finally {
      if (pendingThemeRef.current === t) pendingThemeRef.current = null;
    }
  }, []);

  const chooseTheme = (t: ThemeMode) => {
    setTheme(t);
    applyThemeToDocument(t);
    pendingThemeRef.current = t;
    if (themeTimerRef.current) window.clearTimeout(themeTimerRef.current);
    themeTimerRef.current = window.setTimeout(() => void flushTheme(), 500);
  };

  // Closing the drawer (or unmounting) never loses a pending appearance change.
  useEffect(() => {
    if (!open) void flushTheme();
  }, [open, flushTheme]);
  useEffect(
    () => () => {
      void flushTheme();
      if (savedTimerRef.current) window.clearTimeout(savedTimerRef.current);
      if (appearanceTimerRef.current) window.clearTimeout(appearanceTimerRef.current);
    },
    [flushTheme],
  );

  // New settings from the server: take them, but never overwrite a field the user is editing.
  const baseRef = useRef<FormState | null>(null);
  useEffect(() => {
    if (!settings) return;
    const next = formFromSettings(settings);
    const base = baseRef.current;
    applyForm(next, base ? (k) => same(current[k], base[k]) : undefined);
    baseRef.current = next;
    if (!pendingThemeRef.current) setTheme(settings.theme);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settings]);

  const discard = () => {
    if (settings) applyForm(formFromSettings(settings));
    setGroqApiKeyInput("");
    setOpenrouterApiKeyInput("");
    setTraveler(travelerBase);
    setSaveError("");
  };

  const settingsDirty = useMemo(() => {
    if (!settings) return false;
    return (
      !same({ ...current, agentModels: undefined, agentThinkingLevels: undefined }, { ...formFromSettings(settings), agentModels: undefined, agentThinkingLevels: undefined }) ||
      Boolean(groqApiKeyInput.trim()) ||
      Boolean(openrouterApiKeyInput.trim()) ||
      !sameModelsMap(agentModels, settings.agent_models || {}) ||
      !sameModelsMap(agentThinkingLevels, settings.agent_thinking_levels || {}, "auto")
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    settings,
    voicePolicy,
    writingTone,
    maxHistory,
    maxToolIterations,
    ttsMaxChars,
    engineerSdkModel,
    engineerSdkEffort,
    engineerUseVertex,
    groqApiKeyInput,
    openrouterApiKeyInput,
    agentModels,
    agentThinkingLevels,
  ]);
  const isDirty = settingsDirty || travelerDirty;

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
          <span className="text-fg-2 font-medium">
            {bucket.window === "5h" ? "Ventana de 5 h" : "Cupo semanal"}
          </span>
          <span className="font-mono-tabular text-[11px]">
            <strong className={empty ? "text-ink-rose" : "text-fg"}>Queda {rem} %</strong>
            <span className="text-fg-2"> · gastado {used} %</span>
          </span>
        </div>
        <div className="h-1.5 rounded-full bg-fg/10 overflow-hidden">
          <div className={`h-full rounded-full ${barColor}`} style={{ width: `${rem}%` }} />
        </div>
        {bucket.reset_time && (
          <div className="text-[11px] text-fg-3">{formatResetCountdown(bucket.reset_time)}</div>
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
    if (!isDirty || saving) return;
    setSaving(true);
    setSaveError("");
    try {
      if (settingsDirty) {
        const patchPayload: Partial<RuntimeSettingsResponse> = {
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
      }
      if (travelerDirty) {
        const res = await fetch("/api/browser/profile", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(traveler),
        });
        const data = (await res.json().catch(() => ({}))) as Partial<TravelerProfileResponse> & { detail?: unknown };
        if (!res.ok) {
          const msg = typeof data.detail === "string" ? data.detail : "No se ha podido guardar el perfil de viajero.";
          setTravelerError(msg);
          throw new Error(msg);
        }
        const p = { ...EMPTY_TRAVELER_PROFILE, ...(data.profile || {}) };
        setTraveler(p);
        setTravelerBase(p);
        setTravelerError(null);
      }
      setSavedFeedback(true);
      if (savedTimerRef.current) window.clearTimeout(savedTimerRef.current);
      savedTimerRef.current = window.setTimeout(() => setSavedFeedback(false), 1800);
    } catch (err) {
      setSaveError(err instanceof Error && err.message ? err.message : "No se ha podido guardar.");
    } finally {
      setSaving(false);
    }
  };

  const selectCls =
    "w-full min-h-[40px] rounded-xl border border-line bg-popover px-3 py-2 text-[13px] text-fg truncate focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70";
  const modelLabel = (id: string) =>
    (settings?.available_models || []).concat(settings?.available_sdk_models || []).find((m) => m.id === id)?.label || id;
  const rangeCls = "w-full accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 rounded";

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="settings-drawer-title" maxWidthClass="max-w-2xl">
      <div ref={anchorRef}>
        <DrawerHeader
          id="settings-drawer-title"
          icon={SettingsIcon}
          tint="amber"
          title="Configuración"
          subtitle="Experiencia, modelos de IA y motor de código"
          onClose={onClose}
        >
          <div className="overflow-x-auto">
            <div className="w-max"><Segmented label="Secciones de configuración" value={activeTab} options={TABS} onChange={setActiveTab} /></div>
          </div>
        </DrawerHeader>
      </div>

      <form onSubmit={handleApply} id="settings-drawer-form" className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-6">
        {activeTab === "general" && (
          <>
            <SettingsSection
              title={<SectionLabel icon={Sun}>Apariencia</SectionLabel>}
              hint="Se aplica al momento. Tema del escenario y las gráficas, y cuánto se mueven los agentes."
              right={
                appearanceSaved ? (
                  <span className="inline-flex items-center gap-1 text-[11px] text-ink-emerald" role="status">
                    <Check className="w-3.5 h-3.5" aria-hidden="true" /> Guardado
                  </span>
                ) : undefined
              }
            >
              <div className="grid grid-cols-1 min-[430px]:grid-cols-2 gap-2" role="radiogroup" aria-label="Tema">
                <OptionCard selected={theme === "dark"} icon={Moon} label="Oscuro" hint="Teatro de noche, cálido" onSelect={() => chooseTheme("dark")} />
                <OptionCard selected={theme === "light"} icon={Sun} label="Claro" hint="Alabastro, para el día" onSelect={() => chooseTheme("light")} />
              </div>
              <AgentLifeOptions />
            </SettingsSection>

            <SettingsSection title={<SectionLabel icon={MessageSquareText}>Tono de escritura</SectionLabel>} hint="Personalidad con la que redactan Ian y los especialistas.">
              <div className="grid grid-cols-1 min-[430px]:grid-cols-3 gap-2" role="radiogroup" aria-label="Tono de escritura">
                {(
                  [
                    ["cercano", "Cercano", "Cálido y humano"],
                    ["equilibrado", "Equilibrado", "Claro y natural"],
                    ["directo", "Directo", "Breve y al grano"],
                  ] as const
                ).map(([val, label, sub]) => (
                  <OptionCard key={val} selected={writingTone === val} label={label} hint={sub} onSelect={() => setWritingTone(val)} />
                ))}
              </div>
            </SettingsSection>

            <SettingsSection title={<SectionLabel icon={Volume2}>Respuesta por voz</SectionLabel>} hint="Cuándo te contesta Ian en voz alta (en español).">
              <div className="grid grid-cols-1 min-[430px]:grid-cols-3 gap-2" role="radiogroup" aria-label="Respuesta por voz">
                {(
                  [
                    { id: "match_input", title: "Cuando hablo", desc: "Escribes → texto. Hablas o llamas → voz." },
                    { id: "always", title: "Siempre", desc: "También lee en voz alta las respuestas escritas." },
                    { id: "never", title: "Nunca", desc: "Solo texto, sin síntesis de voz." },
                  ] as const
                ).map((opt) => (
                  <OptionCard key={opt.id} selected={voicePolicy === opt.id} label={opt.title} hint={opt.desc} onSelect={() => setVoicePolicy(opt.id)} />
                ))}
              </div>

              <div className="pt-1 space-y-1.5">
                <div className="flex justify-between gap-2 text-xs text-fg-2">
                  <label htmlFor="settings-tts-max-chars">Longitud máxima del audio</label>
                  <span className="text-fg"><span className="font-mono-tabular">{fmtNumber(ttsMaxChars)}</span> caracteres</span>
                </div>
                <input
                  id="settings-tts-max-chars"
                  type="range"
                  min={150}
                  max={1500}
                  step={50}
                  value={ttsMaxChars}
                  onChange={(e) => setTtsMaxChars(Number(e.target.value))}
                  className={rangeCls}
                />
                <div className="flex justify-between text-[11px] text-fg-3">
                  <span>Titular breve</span>
                  <span>Natural</span>
                  <span>Lectura larga</span>
                </div>
              </div>
            </SettingsSection>

            <SettingsSection title={<SectionLabel icon={Sliders}>Conversación</SectionLabel>} hint="Cuánto recuerda del hilo actual y cuántos pasos puede dar por pregunta.">
              <div className="space-y-1.5">
                <div className="flex justify-between gap-2 text-xs text-fg-2">
                  <label htmlFor="settings-max-history">Memoria del hilo actual</label>
                  <span className="text-fg"><span className="font-mono-tabular">{fmtNumber(maxHistory)}</span> mensajes</span>
                </div>
                <input
                  id="settings-max-history"
                  type="range"
                  min={4}
                  max={40}
                  step={2}
                  value={maxHistory}
                  onChange={(e) => setMaxHistory(Number(e.target.value))}
                  className={rangeCls}
                />
                <div className="flex justify-between text-[11px] text-fg-3">
                  <span>Ligero (4)</span>
                  <span>Recomendado (12)</span>
                  <span>Extenso (40)</span>
                </div>
              </div>
              <div className="pt-2 space-y-1.5">
                <div className="flex justify-between gap-2 text-xs text-fg-2">
                  <label htmlFor="settings-max-tool-iterations">Pasos máximos por pregunta</label>
                  <span className="text-fg"><span className="font-mono-tabular">{fmtNumber(maxToolIterations)}</span> pasos</span>
                </div>
                <input
                  id="settings-max-tool-iterations"
                  type="range"
                  min={6}
                  max={60}
                  step={2}
                  value={maxToolIterations}
                  onChange={(e) => setMaxToolIterations(Number(e.target.value))}
                  className={rangeCls}
                />
                <div className="flex justify-between text-[11px] text-fg-3">
                  <span>Corto (6)</span>
                  <span>Recomendado (24)</span>
                  <span>Profundo (60)</span>
                </div>
              </div>
            </SettingsSection>

            <div className="pt-5 border-t border-line">
              <TravelerProfileFields
                profile={traveler}
                loading={travelerLoading}
                error={travelerError}
                onChange={(key, value) => setTraveler((prev) => ({ ...prev, [key]: value }))}
              />
            </div>

            <div className="pt-5 border-t border-line">
              <PushToggle />
            </div>
          </>
        )}

        {activeTab === "models" && (
          <>
            {/* Bridge health + Live Quotas (% spent vs remaining) */}
            <section className="space-y-3">
              <div
                className={`px-3.5 py-2.5 rounded-xl border text-xs flex items-center justify-between gap-2 ${
                  bridgeOnline
                    ? "border-emerald-400/30 bg-emerald-500/10 text-ink-emerald"
                    : "border-amber-400/30 bg-amber-500/10 text-ink-amber"
                }`}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <Terminal className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <div className="min-w-0">
                    <div className="font-medium">
                      Puente local <code className="font-mono">agy</code>:{" "}
                      {bridgeOnline ? "conectado (cuenta Pro)" : "desconectado"}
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
                    aria-label="Actualizar cupos"
                    title="Actualizar cupos"
                    className="pressable min-w-[40px] min-h-[40px] flex items-center justify-center rounded-xl border border-line bg-surface hover:bg-fg/10 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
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
                      <div key={grp.name} className="p-3 rounded-xl border border-fg/10 bg-fg/[0.02] space-y-2.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-amber">
                          {grp.name}
                        </div>
                        <div className="space-y-2">{grp.buckets.map(renderBucketBar)}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  settings?.agy_usage?.message && (
                    <div className="px-3 py-2 rounded-xl border border-fg/10 bg-fg/[0.02] text-[11px] text-fg-2">
                      Cupos de <code className="font-mono">agy</code> Pro: {settings.agy_usage.message}
                    </div>
                  )
                )}

                {settings?.live_quota && (
                  <div className="p-3 rounded-xl border border-emerald-400/25 bg-emerald-500/[0.05] space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                      <div className="flex items-center gap-1.5 font-semibold text-ink-emerald">
                        <Zap className="w-3.5 h-3.5" aria-hidden="true" />
                        <span>
                          Estado y cupo en vivo · mejor ahora:{" "}
                          <code className="font-mono text-fg">{settings.live_quota.recommended_model}</code>
                        </span>
                      </div>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                          settings.live_quota.under_pressure
                            ? "bg-amber-500/20 text-ink-amber border border-amber-400/35"
                            : "bg-emerald-500/20 text-ink-emerald border border-emerald-400/35"
                        }`}
                      >
                        {settings.live_quota.under_pressure
                          ? "API saturada (usando alternativa)"
                          : `${settings.live_quota.healthy_free_count} gratuitos disponibles`}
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
                                    ? "Sin cupo hoy"
                                    : "404";
                          return (
                            <div
                              key={m.id}
                              className="px-2.5 py-1.5 rounded-lg bg-well border border-fg/8 flex items-center justify-between gap-2 text-[11px]"
                              title={m.last_error || m.quota_note}
                            >
                              <div className="flex items-center gap-1.5 min-w-0">
                                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dotCls}`} />
                                <span className="truncate text-fg font-medium">{m.label}</span>
                              </div>
                              <span className="font-mono-tabular text-[11px] text-fg-2 shrink-0">
                                {stLabel} · {m.calls_today}
                              </span>
                            </div>
                          );
                        })}
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1.5 border-t border-fg/10">
                      <div className="space-y-1">
                        <label className="text-[11px] text-fg-2 flex items-center justify-between">
                          <span>Clave de Groq (gratis, 1.000–14.000/día)</span>
                          <span className="text-[11px] text-fg-2">
                            {settings.groq_configured ? `✓ ${settings.groq_key_hint}` : "No configurada"}
                          </span>
                        </label>
                        <input
                          type="password"
                          autoComplete="off"
                          value={groqApiKeyInput}
                          onChange={(e) => setGroqApiKeyInput(e.target.value)}
                          placeholder={settings.groq_configured ? "Cambiar gsk_…" : "Pega tu clave gsk_…"}
                          className="w-full min-h-[40px] rounded-xl bg-well border border-line px-3 py-2 text-[13px] text-fg placeholder:text-fg-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                        />
                      </div>
                      <div className="space-y-1">
                        <label className="text-[11px] text-fg-2 flex items-center justify-between">
                          <span>Clave de OpenRouter (modelos :free a 0 $)</span>
                          <span className="text-[11px] text-fg-2">
                            {settings.openrouter_configured ? `✓ ${settings.openrouter_key_hint}` : "No configurada"}
                          </span>
                        </label>
                        <input
                          type="password"
                          autoComplete="off"
                          value={openrouterApiKeyInput}
                          onChange={(e) => setOpenrouterApiKeyInput(e.target.value)}
                          placeholder={settings.openrouter_configured ? "Cambiar sk-or-…" : "Pega tu sk-or-…"}
                          className="w-full min-h-[40px] rounded-xl bg-well border border-line px-3 py-2 text-[13px] text-fg placeholder:text-fg-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                        />
                      </div>
                    </div>
                  </div>
                )}

                {settings?.api_quota_summary && (
                  <div className="p-3 rounded-xl border border-sky-400/20 bg-sky-500/[0.04] space-y-1.5">
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="font-semibold text-ink-sky">
                        AI Studio · Hydrogen gratis ({settings.api_quota_summary.hydrogen_daily_limit}/día)
                      </span>
                      <span className="font-mono-tabular text-[11px]">
                        <strong className="text-fg">
                          Queda {settings.api_quota_summary.hydrogen_remaining_pct} % (
                          {settings.api_quota_summary.hydrogen_remaining_today}/
                          {settings.api_quota_summary.hydrogen_daily_limit})
                        </strong>
                        <span className="text-fg-2">
                          {" "}
                          · gastado {settings.api_quota_summary.hydrogen_used_pct} % (
                          {settings.api_quota_summary.hydrogen_used_today} hoy)
                        </span>
                      </span>
                    </div>
                    <div className="h-1.5 rounded-full bg-fg/10 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-sky-400"
                        style={{ width: `${settings.api_quota_summary.hydrogen_remaining_pct}%` }}
                      />
                    </div>
                  </div>
                )}
              </div>

              {claude5hExhausted && anyAgentUsesClaude && (
                <div className="px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-ink-rose flex items-start gap-2">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    Tu cupo de 5 horas para <strong>Claude 5.5</strong> está al <strong>0 %</strong> (
                    {formatResetCountdown(claude5hExhausted.reset_time)}). Mientras tanto usa Gemini 4 Pro o Flash-Lite.
                  </span>
                </div>
              )}

              {/* 2 conversational routes explained clearly side-by-side */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11px]">
                <div className="p-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.04] space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-ink-amber">
                    <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>Vía 1 · Puente agy (cuenta Pro)</span>
                  </div>
                  <p className="text-fg-2 leading-relaxed">
                    Modelos <code className="font-mono text-fg-2">agy-cli/...</code>. Usan tu suscripción Pro en
                    tu PC Windows (<strong className="text-fg">0 € extra de API</strong>). Requieren el puente encendido.
                  </p>
                </div>
                <div className="p-3 rounded-xl border border-sky-400/20 bg-sky-500/[0.04] space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-ink-sky">
                    <KeyRound className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>Vía 2 · AI Studio (clave de API)</span>
                  </div>
                  <p className="text-fg-2 leading-relaxed">
                    Modelos <code className="font-mono text-fg-2">gemini-...</code> directos con tu clave API.
                    Siempre disponibles y muy rápidos (1–4 s en Flash Lite).
                  </p>
                </div>
              </div>
            </section>

            {/* Quick Presets (No emojis, pure lucide icons + explicit path labeling) */}
            <section className="pt-4 border-t border-fg/10 space-y-2.5">
              <h3>
                <SectionLabel icon={Wand2}>Perfiles rápidos de equipo</SectionLabel>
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
                  className="pressable p-2.5 rounded-xl border border-emerald-400/30 bg-emerald-500/10 hover:bg-emerald-500/15 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                >
                  <div className="flex items-center gap-1.5 text-xs font-medium text-ink-emerald">
                    <Zap className="w-3.5 h-3.5" aria-hidden="true" /> Automático gratis
                  </div>
                  <div className="text-[11px] text-fg-2 mt-0.5">Elige solo según el cupo disponible</div>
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
                  className="pressable p-2.5 rounded-xl border border-amber-400/30 bg-amber-500/10 hover:bg-amber-500/15 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                >
                  <div className="flex items-center gap-1.5 text-xs font-medium text-ink-amber">
                    <Sparkles className="w-3.5 h-3.5" aria-hidden="true" /> Puente Pro (agy)
                  </div>
                  <div className="text-[11px] text-fg-2 mt-0.5">Tu cupo Pro · 0 € de API</div>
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
                  className="pressable p-2.5 rounded-xl border border-indigo-400/30 bg-indigo-500/10 hover:bg-indigo-500/15 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                >
                  <div className="flex items-center gap-1.5 text-xs font-medium text-ink-indigo">
                    <KeyRound className="w-3.5 h-3.5" aria-hidden="true" /> Híbrido con API
                  </div>
                  <div className="text-[11px] text-fg-2 mt-0.5">Hydrogen + Flash-Lite</div>
                </button>
              </div>
            </section>

            {/* Offline bridge warning if any agent targets agy-cli while offline */}
            {!bridgeOnline && anyAgentUsesBridge && (
              <div className="px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-ink-rose flex items-start gap-2">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                <span>
                  Hay agentes asignados a <code className="font-mono">agy-cli/...</code> mientras el puente está
                  desconectado. Enciende <code className="font-mono">scripts/start_agy_bridge.ps1</code> o cámbialos a
                  vía AI Studio.
                </span>
              </div>
            )}

            {/* Per-agent model routing + Thinking Level */}
            <section className="pt-4 border-t border-fg/10 space-y-2">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3>
                  <SectionLabel icon={Cpu}>Modelo y razonamiento por agente</SectionLabel>
                </h3>
                <span className="text-[11px] text-fg-3">«Automático» sigue el sufijo del modelo (-low/-high)</span>
              </div>
              <div className="divide-y divide-fg/8 border-y border-fg/10">
                {Object.values(ROLE_PROFILES).map((prof) => {
                  const selectId = `agent-model-${prof.id}`;
                  const thinkId = `agent-thinking-${prof.id}`;
                  const currentModel =
                    agentModels[prof.id] || settings?.specialist_model || "gemini-3.1-flash-lite";
                  const currentThinking = agentThinkingLevels[prof.id] || "auto";
                  const usesBridge = isAgyBridgeModel(currentModel);
                  const thinkingOverridden = currentThinking !== "auto";
                  return (
                    <div key={prof.id} className="py-3 space-y-2">
                      <label htmlFor={selectId} className="cursor-pointer min-w-0 block">
                        <div className="flex items-center gap-2">
                          <AgentTitle name={prof.name} profession={prof.profession} color={agentColor(prof.id)} compact />
                          <span
                            className={`text-[9.5px] px-1.5 py-0.5 rounded font-medium shrink-0 ${
                              usesBridge
                                ? isClaudeModel(currentModel)
                                  ? "bg-indigo-500/15 text-ink-indigo"
                                  : "bg-amber-500/15 text-ink-amber"
                                : "bg-sky-500/15 text-ink-sky"
                            }`}
                          >
                            {usesBridge ? (isClaudeModel(currentModel) ? "agy · Claude" : "agy · Gemini") : "Clave de API"}
                          </span>
                        </div>
                        {prof.id === "engineer" && (
                          <span className="block text-[11px] text-fg-2 mt-0.5">
                            Chat y decisiones · el código usa el «Motor de código»
                          </span>
                        )}
                      </label>

                      <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-2">
                        <select
                          id={selectId}
                          value={currentModel}
                          onChange={(e) =>
                            setAgentModels((prev) => ({
                              ...prev,
                              [prof.id]: e.target.value,
                            }))
                          }
                          title={modelLabel(currentModel)}
                          aria-label={`Modelo de ${prof.name}`}
                          style={{ backgroundColor: "var(--surface-select)" }}
                          className={selectCls}
                        >
                          {renderGroupedOptions(
                            bridgeGeminiModels,
                            bridgeClaudeModels,
                            apiModels,
                            "AI Studio · API directa (GEMINI_API_KEY)",
                          )}
                        </select>

                        <select
                          id={thinkId}
                          aria-label={`Razonamiento de ${prof.name}`}
                          title={`Razonamiento: ${thinkingLabel(currentThinking)}`}
                          value={currentThinking}
                          onChange={(e) =>
                            setAgentThinkingLevels((prev) => ({
                              ...prev,
                              [prof.id]: e.target.value,
                            }))
                          }
                          style={{ backgroundColor: "var(--surface-select)" }}
                          className={`min-h-[40px] border rounded-xl px-2.5 py-2 text-[13px] w-[128px] shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
                            thinkingOverridden ? "border-accent/45 text-fg" : "border-line text-fg-2"
                          }`}
                        >
                          {thinkingOptions.map((opt) => (
                            <option key={opt.id} value={opt.id} style={{ backgroundColor: "var(--surface-select)" }}>
                              {thinkingLabel(opt.id, opt.label)}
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
                <h3 className="font-display text-base font-medium text-fg">
                  Motor de código de Valencia
                </h3>
                <p className="text-xs text-fg-2 mt-1 leading-relaxed">
                  A diferencia de los modelos de conversación, este ajuste elige el{" "}
                  <strong className="text-fg">motor técnico</strong> con el que Valencia lee, analiza o
                  modifica archivos del repositorio.
                </p>
              </div>

              <div className="divide-y divide-fg/8 border-y border-fg/10 text-[11px]">
                <div className="py-2.5 flex items-start gap-2.5">
                  <Sparkles className="w-3.5 h-3.5 text-ink-amber shrink-0 mt-0.5" aria-hidden="true" />
                  <div>
                    <span className="font-semibold text-ink-amber">Opción A · Puente agy Pro (agy-cli/…)</span>
                    <p className="text-fg-2">
                      Delega la tarea al CLI de Antigravity en tu PC Windows con tu cuenta Pro (sin gastar clave de API ni
                      el límite de 20 peticiones al día).
                    </p>
                  </div>
                </div>
                <div className="py-2.5 flex items-start gap-2.5">
                  <Code2 className="w-3.5 h-3.5 text-ink-indigo shrink-0 mt-0.5" aria-hidden="true" />
                  <div>
                    <span className="font-semibold text-ink-indigo">
                      Opción B · Antigravity directo (gemini-4-hydrogen / 3.1-pro)
                    </span>
                    <p className="text-fg-2">
                      Ejecuta el motor dentro del servidor con <code className="font-mono">GEMINI_API_KEY</code>{" "}
                      o <strong className="text-fg">Vertex Express</strong> si lo activas abajo.
                    </p>
                  </div>
                </div>
              </div>
            </section>

            {/* Single unified selector + opt-in manual ID toggle (no duplicate field!) */}
            <section className="pt-2 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="engineer-sdk-model" className="text-xs font-medium text-fg">
                  Motor de ejecución para Valencia
                </label>
                <span
                  className={`text-[11px] px-2 py-0.5 rounded-full font-medium ${
                    sdkUsesBridge
                      ? "bg-amber-500/15 text-ink-amber border border-amber-400/30"
                      : "bg-indigo-500/15 text-ink-indigo border border-indigo-400/30"
                  }`}
                >
                  {sdkUsesBridge ? "Vía puente agy (Pro)" : "Vía Antigravity directo"}
                </span>
              </div>

              {!customSdkInput ? (
                <select
                  id="engineer-sdk-model"
                  value={engineerSdkModel}
                  onChange={(e) => setEngineerSdkModel(e.target.value)}
                  title={modelLabel(engineerSdkModel)}
                  style={{ backgroundColor: "var(--surface-select)" }}
                  className={selectCls}
                >
                  {renderGroupedOptions(
                    sdkBridgeGeminiModels,
                    sdkBridgeClaudeModels,
                    sdkDirectModels,
                    "Antigravity directo · API / Vertex",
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
                  className="w-full min-h-[40px] rounded-xl border border-line px-3 py-2 text-[13px] font-mono-tabular text-fg placeholder:text-fg-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                />
              )}

              <div className="flex items-center justify-between text-[11px]">
                <button
                  type="button"
                  onClick={() => setCustomSdkInput((v) => !v)}
                  className="min-h-[36px] text-ink-amber underline underline-offset-4 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                >
                  {customSdkInput ? "Volver al selector guiado" : "Escribir ID de modelo manualmente"}
                </button>
              </div>

              {/* SDK Thinking Level / Effort segmented selector */}
              <div className="pt-2 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-fg">Razonamiento del motor</span>
                  <span className="text-[11px] text-fg-2">
                    {engineerSdkEffort === "auto"
                      ? "Automático según el sufijo del modelo"
                      : `Fijado en «${thinkingLabel(engineerSdkEffort)}»`}
                  </span>
                </div>
                <div className="grid grid-cols-2 min-[430px]:grid-cols-4 gap-1.5" role="radiogroup" aria-label="Razonamiento del motor">
                  {thinkingOptions.map((opt) => {
                    const active = engineerSdkEffort === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        role="radio"
                        aria-checked={active}
                        onClick={() => setEngineerSdkEffort(opt.id)}
                        className={`pressable min-h-[40px] px-2 py-1.5 rounded-xl border text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
                          active ? "border-accent/45 bg-accent/15 text-fg" : "border-line bg-surface text-fg-2 hover:text-fg"
                        }`}
                      >
                        {thinkingLabel(opt.id, opt.short_label || opt.id)}
                      </button>
                    );
                  })}
                </div>
              </div>

              {!bridgeOnline && sdkUsesBridge && (
                <div className="px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-ink-rose flex items-start gap-2">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    El puente <code className="font-mono">agy</code> está apagado en Windows: Valencia no podrá
                    programar hasta que lances <code className="font-mono">scripts/start_agy_bridge.ps1</code>.
                  </span>
                </div>
              )}
            </section>

            {/* Context-aware Vertex Express Switch */}
            <section className="pt-4 border-t border-fg/10">
              <div className="flex items-center justify-between gap-4">
                <div className="min-w-0">
                  <div className="text-xs font-medium text-fg">Usar Vertex Express</div>
                  <p className="text-[11px] text-fg-2 mt-0.5 leading-relaxed">
                    {sdkUsesBridge
                      ? "No aplica mientras Valencia use el puente agy (agy-cli/…)."
                      : "Envía el motor directo por Vertex Express en lugar de AI Studio."}
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={engineerUseVertex}
                  disabled={sdkUsesBridge}
                  aria-label="Usar Vertex Express para el motor de código"
                  onClick={() => setEngineerUseVertex((v) => !v)}
                  className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 disabled:opacity-40 disabled:cursor-not-allowed ${
                    engineerUseVertex && !sdkUsesBridge ? "bg-accent/35 border-accent/60" : "bg-fg/10 border-line-strong"
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`inline-block h-4 w-4 transform rounded-full transition-transform duration-150 ${engineerUseVertex && !sdkUsesBridge ? "bg-accent" : "bg-fg-2"} ${
                      engineerUseVertex && !sdkUsesBridge ? "translate-x-5" : "translate-x-1"
                    }`}
                  />
                </button>
              </div>
            </section>
          </>
        )}
      </form>

      <div className="px-4 sm:px-6 py-3 border-t border-line flex items-center justify-between gap-3 shrink-0">
        <div className="text-xs flex items-center gap-2 min-w-0" aria-live="polite">
          {saveError ? (
            <span className="text-ink-rose truncate">{saveError}</span>
          ) : savedFeedback ? (
            <span className="inline-flex items-center gap-1.5 text-ink-emerald font-medium">
              <Check className="w-3.5 h-3.5" aria-hidden="true" /> Guardado
            </span>
          ) : isDirty ? (
            <span className="inline-flex items-center gap-1.5 text-ink-amber">
              <span aria-hidden="true" className="w-1.5 h-1.5 rounded-full bg-accent" /> Cambios sin guardar
            </span>
          ) : (
            <span className="text-fg-3">Todo guardado</span>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {isDirty && (
            <Button variant="ghost" icon={RotateCcw} onClick={discard} disabled={saving}>
              Descartar
            </Button>
          )}
          <Button type="submit" form="settings-drawer-form" variant="primary" disabled={saving || !isDirty}>
            {saving ? "Guardando…" : "Guardar"}
          </Button>
        </div>
      </div>
    </DrawerShell>
  );
};

const AGENT_LIFE_OPTIONS: Array<{ id: AgentLifeMode; label: string; hint: string }> = [
  { id: "off", label: "Quietos", hint: "Caras estáticas, sin animación" },
  { id: "subtle", label: "Sutiles", hint: "Respiran, miran y muestran su herramienta" },
  { id: "free", label: "Libres", hint: "Al delegar, salen a volar por los márgenes del chat" },
];

/** «Agentes vivos»: a browser-only preference, applied at once like the theme. */
const AgentLifeOptions: React.FC = () => {
  const { mode, setMode, reducedMotion } = useAgentLife();
  return (
    <div className="space-y-2">
      <p className="text-xs text-fg-2 pt-1">Agentes vivos · en este navegador</p>
      <div className="grid grid-cols-1 min-[430px]:grid-cols-3 gap-2" role="radiogroup" aria-label="Animación de los agentes">
        {AGENT_LIFE_OPTIONS.map((opt) => (
          <OptionCard key={opt.id} selected={mode === opt.id} label={opt.label} hint={opt.hint} onSelect={() => setMode(opt.id)} />
        ))}
      </div>
      {reducedMotion && (
        <p className="text-xs text-ink-amber">Tu sistema pide reducir movimiento: los agentes se quedan quietos aunque elijas otra opción.</p>
      )}
    </div>
  );
};
