import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BellRing,
  Check,
  Code2,
  Cpu,
  KeyRound,
  MessageSquareText,
  Palette,
  Plane,
  RefreshCw,
  RotateCcw,
  Settings as SettingsIcon,
  Sliders,
  Sparkles,
  Terminal,
  Volume2,
  Wand2,
  Zap,
} from "lucide-react";
import type {
  AgyUsageBucket,
  ModelCatalogOption,
  DesignId,
  RuntimeSettingsResponse,
  ThemeId,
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
import { Button, DrawerHeader, SectionLabel } from "./ui/kit";
import { OptionCard, SettingsSection } from "./settings/OptionCard";
import { AttentionScheduleView } from "./settings/AttentionSchedule";
import { TravelerProfileFields } from "./settings/TravelerProfileFields";
import { SettingsNav, type SettingsNavItem } from "./settings/SettingsNav";
import { useFocusDialogPanel } from "./agents/focusPanel";
import { agentColor, thinkingLabel } from "../utils/agents";
import { fmtNumber } from "../utils/format";
import { applyAppearance, resolveAppearance, themeForDesignSwitch } from "../utils/design";
import { AppearancePicker } from "./settings/AppearancePicker";

interface SettingsPanelProps {
  /** Si es false el panel queda en reposo (no carga el perfil de viajero y guarda la apariencia pendiente). */
  open?: boolean;
  settings: RuntimeSettingsResponse | null;
  onSave: (patch: Partial<RuntimeSettingsResponse>) => Promise<void>;
  onRefreshQuotas?: () => Promise<void>;
  /** Sin `onClose` la cabecera no pinta la X (p. ej. dentro de una ventana flotante). */
  onClose?: () => void;
  /** Pinta la cabecera propia. Por defecto sí. */
  showHeader?: boolean;
}

interface SettingsDrawerProps {
  open: boolean;
  settings: RuntimeSettingsResponse | null;
  onSave: (patch: Partial<RuntimeSettingsResponse>) => Promise<void>;
  onRefreshQuotas?: () => Promise<void>;
  onClose: () => void;
}

type SettingsTab = "appearance" | "assistant" | "alerts" | "traveler" | "models" | "sdk";

/** Lo que `/api/attention` expone en lectura (el horario viene en `settings.attention`). */
interface AttentionTopicStat {
  sent: number;
  useful?: number;
  noise?: number;
  noise_ratio?: number;
  demoted?: boolean;
}
interface AttentionOverview {
  topics: Record<string, AttentionTopicStat>;
  queued: unknown[];
  pushes_today: number;
}

/** Color de cada sección (Juguete tiñe cada tesela). */
const AGENT_TONE: Record<string, string> = { orchestrator: "amber", graphics: "rose", browser: "sky", engineer: "indigo" };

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

const TABS: SettingsNavItem<SettingsTab>[] = [
  { id: "appearance", label: "Apariencia", icon: Palette, hint: "Diseño, tema y agentes vivos", tone: "amber" },
  { id: "assistant", label: "Asistente", icon: MessageSquareText, hint: "Tono, voz y conversación", tone: "sky" },
  { id: "alerts", label: "Avisos", icon: BellRing, hint: "Notificaciones y atención", tone: "rose" },
  { id: "traveler", label: "Viajero", icon: Plane, hint: "Datos que usa Elias", tone: "emerald" },
  { id: "models", label: "Modelos de IA", icon: Cpu, hint: "Cupos, perfiles y modelo por agente", tone: "indigo" },
  { id: "sdk", label: "Motor de código", icon: Code2, hint: "Cómo programa Valencia", tone: "indigo" },
];
const TAB_TONE: Record<SettingsTab, string> = {
  appearance: "amber",
  assistant: "sky",
  alerts: "rose",
  traveler: "emerald",
  models: "indigo",
  sdk: "indigo",
};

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

/**
 * Contenido de Configuración, sin marco de cajón: lo monta `SettingsDrawer` (superposición) y podrá
 * montarlo una ventana flotante. Recibe los ajustes del servidor y devuelve los cambios por `onSave`.
 */
export const SettingsPanel: React.FC<SettingsPanelProps> = ({
  open = true,
  settings,
  onSave,
  onRefreshQuotas,
  onClose,
  showHeader = true,
}) => {
  const [activeTab, setActiveTab] = useState<SettingsTab>("appearance");
  const [design, setDesign] = useState<DesignId>("teatro");
  const [theme, setTheme] = useState<ThemeId>("dark");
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
  const pendingAppearanceRef = useRef<{ design: DesignId; theme: ThemeId } | null>(null);
  const appearanceFlushRef = useRef<number | null>(null);
  const appearanceTimerRef = useRef<number | null>(null);

  const flushAppearance = useCallback(async () => {
    if (appearanceFlushRef.current) window.clearTimeout(appearanceFlushRef.current);
    appearanceFlushRef.current = null;
    const pending = pendingAppearanceRef.current;
    if (!pending) return;
    try {
      const saved = settingsRef.current;
      if (saved?.design !== pending.design || saved?.theme !== pending.theme) await onSaveRef.current(pending);
      setAppearanceSaved(true);
      if (appearanceTimerRef.current) window.clearTimeout(appearanceTimerRef.current);
      appearanceTimerRef.current = window.setTimeout(() => setAppearanceSaved(false), 1600);
    } finally {
      if (pendingAppearanceRef.current === pending) pendingAppearanceRef.current = null;
    }
  }, []);

  /** Diseño + tema: se aplican a la página al instante y se guardan en el servidor con retardo. */
  const chooseAppearance = (d: DesignId, t: ThemeId) => {
    const next = resolveAppearance(d, t);
    setDesign(next.design);
    setTheme(next.theme);
    applyAppearance(next.design, next.theme);
    pendingAppearanceRef.current = next;
    if (appearanceFlushRef.current) window.clearTimeout(appearanceFlushRef.current);
    appearanceFlushRef.current = window.setTimeout(() => void flushAppearance(), 500);
  };

  // Closing the drawer (or unmounting) never loses a pending appearance change.
  useEffect(() => {
    if (!open) void flushAppearance();
  }, [open, flushAppearance]);
  useEffect(
    () => () => {
      void flushAppearance();
      if (savedTimerRef.current) window.clearTimeout(savedTimerRef.current);
      if (appearanceTimerRef.current) window.clearTimeout(appearanceTimerRef.current);
    },
    [flushAppearance],
  );

  // New settings from the server: take them, but never overwrite a field the user is editing.
  const baseRef = useRef<FormState | null>(null);
  useEffect(() => {
    if (!settings) return;
    const next = formFromSettings(settings);
    const base = baseRef.current;
    applyForm(next, base ? (k) => same(current[k], base[k]) : undefined);
    baseRef.current = next;
    if (!pendingAppearanceRef.current) {
      const next = resolveAppearance(settings.design, settings.theme);
      setDesign(next.design);
      setTheme(next.theme);
    }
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

  // Atención (solo lectura): estadísticas de /api/attention; el horario (silencio, resúmenes, tope)
  // llega en `settings.attention` y se cambia en el .env del servidor.
  const [attention, setAttention] = useState<AttentionOverview | null>(null);
  const [attentionLoading, setAttentionLoading] = useState(false);
  useEffect(() => {
    if (!open || activeTab !== "alerts") return;
    let cancelled = false;
    setAttentionLoading(true);
    fetch("/api/attention")
      .then(async (res) => (res.ok ? ((await res.json()) as AttentionOverview) : null))
      .then((data) => {
        if (!cancelled) setAttention(data);
      })
      .catch(() => {
        if (!cancelled) setAttention(null);
      })
      .finally(() => {
        if (!cancelled) setAttentionLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, activeTab]);

  const selectCls =
    "drw-field w-full min-h-[40px] rounded-xl border border-line bg-popover px-3 py-2 text-[13px] text-fg truncate focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70";
  const modelLabel = (id: string) =>
    (settings?.available_models || []).concat(settings?.available_sdk_models || []).find((m) => m.id === id)?.label || id;
  const rangeCls = "drw-range w-full accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 rounded";

  const renderRange = (opts: {
    id: string;
    label: string;
    value: number;
    min: number;
    max: number;
    step: number;
    unit: string;
    marks: [string, string, string];
    onChange: (v: number) => void;
  }) => (
    <div className="cfg-range space-y-1.5">
      <div className="flex justify-between gap-2 text-xs text-fg-2">
        <label htmlFor={opts.id}>{opts.label}</label>
        <span className="cfg-range__value text-fg">
          <span className="font-mono-tabular">{fmtNumber(opts.value)}</span> {opts.unit}
        </span>
      </div>
      <input
        id={opts.id}
        type="range"
        min={opts.min}
        max={opts.max}
        step={opts.step}
        value={opts.value}
        onChange={(e) => opts.onChange(Number(e.target.value))}
        className={rangeCls}
      />
      <div className="flex justify-between text-[11px] text-fg-3">
        <span>{opts.marks[0]}</span>
        <span>{opts.marks[1]}</span>
        <span>{opts.marks[2]}</span>
      </div>
    </div>
  );

  const bridgeBand = (
    <div
      data-kind={bridgeOnline ? "ok" : "warn"}
      className={`drw-note cfg-bridge px-3.5 py-2.5 rounded-xl border text-xs flex items-center justify-between gap-2 ${
        bridgeOnline ? "border-emerald-400/30 bg-emerald-500/10 text-ink-emerald" : "border-amber-400/30 bg-amber-500/10 text-ink-amber"
      }`}
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <Terminal className="w-4 h-4 shrink-0" aria-hidden="true" />
        <div className="min-w-0">
          <div className="font-medium">
            Puente local <code className="font-mono">agy</code>: {bridgeOnline ? "conectado (cuenta Pro)" : "desconectado"}
          </div>
          <div className="text-[11px] opacity-85 truncate">
            {settings?.agy_bridge_status?.message || "Lanza scripts/start_agy_bridge.ps1 en Windows para usar modelos agy-cli/"}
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
          className="pressable cfg-icon-btn min-w-[40px] min-h-[40px] flex items-center justify-center rounded-xl border border-line bg-surface hover:bg-fg/10 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${refreshingQuotas ? "animate-spin" : ""}`} aria-hidden="true" />
        </button>
      )}
    </div>
  );

  const keyField = (opts: {
    label: string;
    configured: boolean | undefined;
    hint: string | undefined;
    placeholderSet: string;
    placeholderNew: string;
    value: string;
    onChange: (v: string) => void;
  }) => (
    <div className="space-y-1">
      <label className="text-[11px] text-fg-2 flex items-center justify-between gap-2">
        <span>{opts.label}</span>
        <span className="text-[11px] text-fg-2 shrink-0">{opts.configured ? `✓ ${opts.hint}` : "No configurada"}</span>
      </label>
      <input
        type="password"
        autoComplete="off"
        value={opts.value}
        onChange={(e) => opts.onChange(e.target.value)}
        placeholder={opts.configured ? opts.placeholderSet : opts.placeholderNew}
        className="drw-field w-full min-h-[40px] rounded-xl bg-well border border-line px-3 py-2 text-[13px] text-fg placeholder:text-fg-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
      />
    </div>
  );

  const profileBtn = (opts: {
    tone: "emerald" | "amber" | "indigo";
    icon: React.ComponentType<{ className?: string }>;
    title: string;
    sub: string;
    onClick: () => void;
  }) => {
    const Icon = opts.icon;
    const cls =
      opts.tone === "emerald"
        ? "border-emerald-400/30 bg-emerald-500/10 hover:bg-emerald-500/15 text-ink-emerald"
        : opts.tone === "amber"
          ? "border-amber-400/30 bg-amber-500/10 hover:bg-amber-500/15 text-ink-amber"
          : "border-indigo-400/30 bg-indigo-500/10 hover:bg-indigo-500/15 text-ink-indigo";
    return (
      <button
        type="button"
        onClick={opts.onClick}
        data-tone={opts.tone}
        className={`pressable cfg-profile p-2.5 rounded-xl border text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${cls}`}
      >
        <div className="cfg-profile__title flex items-center gap-1.5 text-xs font-medium">
          <Icon className="w-3.5 h-3.5" aria-hidden="true" /> {opts.title}
        </div>
        <div className="cfg-profile__sub text-[11px] text-fg-2 mt-0.5">{opts.sub}</div>
      </button>
    );
  };

  const tabs: Record<SettingsTab, React.ReactNode> = {
    appearance: (
      <>
        <SettingsSection
          tone="amber"
          title={<SectionLabel icon={Palette}>Diseño y tema</SectionLabel>}
          hint="Se aplica al momento y se guarda en el servidor, así que lo ves igual en el ordenador y en el móvil."
          right={
            appearanceSaved ? (
              <span className="inline-flex items-center gap-1 text-[11px] text-ink-emerald" role="status">
                <Check className="w-3.5 h-3.5" aria-hidden="true" /> Guardado
              </span>
            ) : undefined
          }
        >
          <AppearancePicker design={design} theme={theme} onChange={chooseAppearance} themeForDesign={(d) => themeForDesignSwitch(d, theme, design)} />
        </SettingsSection>
        <SettingsSection tone="sky" title={<SectionLabel icon={Sparkles}>Agentes vivos</SectionLabel>} hint="Cuánto se mueven los agentes en la escena. Solo afecta a este navegador.">
          <AgentLifeOptions />
        </SettingsSection>
      </>
    ),

    assistant: (
      <>
        <SettingsSection tone="amber" title={<SectionLabel icon={MessageSquareText}>Tono de escritura</SectionLabel>} hint="Personalidad con la que redactan Ian y los especialistas.">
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

        <SettingsSection tone="sky" title={<SectionLabel icon={Volume2}>Respuesta por voz</SectionLabel>} hint="Cuándo te contesta Ian en voz alta (en español).">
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
          <div className="pt-1">
            {renderRange({
              id: "settings-tts-max-chars",
              label: "Longitud máxima del audio",
              value: ttsMaxChars,
              min: 150,
              max: 1500,
              step: 50,
              unit: "caracteres",
              marks: ["Titular breve", "Natural", "Lectura larga"],
              onChange: setTtsMaxChars,
            })}
          </div>
        </SettingsSection>

        <SettingsSection tone="emerald" title={<SectionLabel icon={Sliders}>Conversación</SectionLabel>} hint="Cuánto recuerda del hilo actual y cuántos pasos puede dar por pregunta.">
          {renderRange({
            id: "settings-max-history",
            label: "Memoria del hilo actual",
            value: maxHistory,
            min: 4,
            max: 40,
            step: 2,
            unit: "mensajes",
            marks: ["Ligero (4)", "Recomendado (12)", "Extenso (40)"],
            onChange: setMaxHistory,
          })}
          <div className="pt-2">
            {renderRange({
              id: "settings-max-tool-iterations",
              label: "Pasos máximos por pregunta",
              value: maxToolIterations,
              min: 6,
              max: 60,
              step: 2,
              unit: "pasos",
              marks: ["Corto (6)", "Recomendado (24)", "Profundo (60)"],
              onChange: setMaxToolIterations,
            })}
          </div>
        </SettingsSection>
      </>
    ),

    alerts: (
      <>
        <SettingsSection tone="rose" title={<span className="sr-only">Notificaciones push</span>}>
          <PushToggle />
        </SettingsSection>

        <SettingsSection
          tone="amber"
          title={<SectionLabel icon={BellRing}>Atención</SectionLabel>}
          hint="Ian agrupa y modera los avisos para no molestarte. Este es el horario del servidor y lo que ha enviado hoy."
        >
          <AttentionScheduleView attention={settings?.attention} />
          {attentionLoading && !attention ? (
            <p className="text-xs text-fg-3">Cargando…</p>
          ) : !attention ? (
            <p className="text-xs text-fg-3">No se ha podido leer el estado de la atención.</p>
          ) : (
            <div className="cfg-attention space-y-3">
              <div className="grid grid-cols-2 gap-2">
                <div className="cfg-stat" data-tone="rose">
                  <span className="cfg-stat__label">Avisos enviados hoy</span>
                  <span className="cfg-stat__value font-mono-tabular">{fmtNumber(attention.pushes_today)}</span>
                </div>
                <div className="cfg-stat" data-tone="sky">
                  <span className="cfg-stat__label">En cola para el resumen</span>
                  <span className="cfg-stat__value font-mono-tabular">{fmtNumber(attention.queued.length)}</span>
                </div>
              </div>
              {Object.keys(attention.topics).length > 0 && (
                <ul className="cfg-topics space-y-1.5" aria-label="Avisos por tema">
                  {Object.entries(attention.topics)
                    .sort((a, b) => b[1].sent - a[1].sent)
                    .map(([topic, st]) => (
                      <li key={topic} className="cfg-topic flex items-center justify-between gap-2 rounded-xl border border-line bg-fg/[0.02] px-3 py-2 text-xs">
                        <span className="min-w-0 truncate text-fg first-letter:uppercase">{topic.replace(/_/g, " ")}</span>
                        <span className="shrink-0 text-fg-2 font-mono-tabular">
                          {fmtNumber(st.sent)} enviados
                          {(st.useful || 0) + (st.noise || 0) > 0 ? ` · ${fmtNumber(st.useful || 0)} útiles · ${fmtNumber(st.noise || 0)} ruido` : ""}
                          {st.demoted ? " · rebajado" : ""}
                        </span>
                      </li>
                    ))}
                </ul>
              )}
            </div>
          )}
        </SettingsSection>
      </>
    ),

    traveler: (
      <SettingsSection tone="emerald" title={<span className="sr-only">Perfil de viajero</span>}>
        <TravelerProfileFields
          profile={traveler}
          loading={travelerLoading}
          error={travelerError}
          onChange={(key, value) => setTraveler((prev) => ({ ...prev, [key]: value }))}
        />
      </SettingsSection>
    ),

    models: (
      <>
        <SettingsSection tone="indigo" title={<SectionLabel icon={Zap}>Cupos y estado</SectionLabel>} hint="Qué vías de modelos tienes disponibles ahora mismo y cuánto cupo queda.">
          {bridgeBand}

          {/* Cupos en vivo: grupos de agy Pro + AI Studio diario */}
          <div className="space-y-2.5">
            {settings?.agy_usage?.groups && settings.agy_usage.groups.length > 0 ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {settings.agy_usage.groups.map((grp) => (
                  <div key={grp.name} className="cfg-quota p-3 rounded-xl border border-fg/10 bg-fg/[0.02] space-y-2.5">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-amber">{grp.name}</div>
                    <div className="space-y-2">{grp.buckets.map(renderBucketBar)}</div>
                  </div>
                ))}
              </div>
            ) : (
              settings?.agy_usage?.message && (
                <div className="cfg-quota px-3 py-2 rounded-xl border border-fg/10 bg-fg/[0.02] text-[11px] text-fg-2">
                  Cupos de <code className="font-mono">agy</code> Pro: {settings.agy_usage.message}
                </div>
              )
            )}

            {settings?.live_quota && (
              <div className="cfg-quota p-3 rounded-xl border border-emerald-400/25 bg-emerald-500/[0.05] space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div className="flex items-center gap-1.5 font-semibold text-ink-emerald">
                    <Zap className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>
                      Estado y cupo en vivo · mejor ahora: <code className="font-mono text-fg">{settings.live_quota.recommended_model}</code>
                    </span>
                  </div>
                  <span
                    className={`drw-pill px-2 py-0.5 rounded-full text-[11px] font-medium ${
                      settings.live_quota.under_pressure
                        ? "bg-amber-500/20 text-ink-amber border border-amber-400/35"
                        : "bg-emerald-500/20 text-ink-emerald border border-emerald-400/35"
                    }`}
                  >
                    {settings.live_quota.under_pressure ? "API saturada (usando alternativa)" : `${settings.live_quota.healthy_free_count} gratuitos disponibles`}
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
                          className="cfg-model-chip px-2.5 py-1.5 rounded-lg bg-well border border-fg/8 flex items-center justify-between gap-2 text-[11px]"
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

                <div className="grid grid-cols-1 sm:grid-cols-2 sm:items-end gap-2 pt-1.5 border-t border-fg/10">
                  {keyField({
                    label: "Clave de Groq (plan Free)",
                    configured: settings.groq_configured,
                    hint: settings.groq_key_hint,
                    placeholderSet: "Cambiar gsk_…",
                    placeholderNew: "Pega tu clave gsk_…",
                    value: groqApiKeyInput,
                    onChange: setGroqApiKeyInput,
                  })}
                  {keyField({
                    label: "Clave de OpenRouter (modelos :free a 0 $)",
                    configured: settings.openrouter_configured,
                    hint: settings.openrouter_key_hint,
                    placeholderSet: "Cambiar sk-or-…",
                    placeholderNew: "Pega tu sk-or-…",
                    value: openrouterApiKeyInput,
                    onChange: setOpenrouterApiKeyInput,
                  })}
                </div>
              </div>
            )}

            {settings?.api_quota_summary && (
              <div className="cfg-quota p-3 rounded-xl border border-sky-400/20 bg-sky-500/[0.04] space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[11px]">
                  <span className="font-semibold text-ink-sky">
                    AI Studio · Hydrogen gratis ({settings.api_quota_summary.hydrogen_daily_limit}/día)
                  </span>
                  <span className="font-mono-tabular text-[11px]">
                    <strong className="text-fg">
                      Queda {settings.api_quota_summary.hydrogen_remaining_pct} % ({settings.api_quota_summary.hydrogen_remaining_today}/
                      {settings.api_quota_summary.hydrogen_daily_limit})
                    </strong>
                    <span className="text-fg-2">
                      {" "}
                      · gastado {settings.api_quota_summary.hydrogen_used_pct} % ({settings.api_quota_summary.hydrogen_used_today} hoy)
                    </span>
                  </span>
                </div>
                <div className="drw-bar h-1.5 rounded-full bg-fg/10 overflow-hidden">
                  <div className="h-full rounded-full bg-sky-400" style={{ width: `${settings.api_quota_summary.hydrogen_remaining_pct}%` }} />
                </div>
              </div>
            )}
          </div>

          {claude5hExhausted && anyAgentUsesClaude && (
            <div data-kind="error" className="drw-note px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-ink-rose flex items-start gap-2">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
              <span>
                Tu cupo de 5 horas para <strong>Claude 5.5</strong> está al <strong>0 %</strong> ({formatResetCountdown(claude5hExhausted.reset_time)}). Mientras tanto usa
                Gemini 4 Pro o Flash-Lite.
              </span>
            </div>
          )}

          {/* Las dos vías de conversación, explicadas */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11px]">
            <div className="cfg-route p-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.04] space-y-1" data-tone="amber">
              <div className="flex items-center gap-1.5 font-semibold text-ink-amber">
                <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Vía 1 · Puente agy (cuenta Pro)</span>
              </div>
              <p className="text-fg-2 leading-relaxed">
                Modelos <code className="font-mono text-fg-2">agy-cli/...</code>. Usan tu suscripción Pro en tu PC Windows (<strong className="text-fg">0 € extra de API</strong>).
                Requieren el puente encendido.
              </p>
            </div>
            <div className="cfg-route p-3 rounded-xl border border-sky-400/20 bg-sky-500/[0.04] space-y-1" data-tone="sky">
              <div className="flex items-center gap-1.5 font-semibold text-ink-sky">
                <KeyRound className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Vía 2 · AI Studio (clave de API)</span>
              </div>
              <p className="text-fg-2 leading-relaxed">
                Modelos <code className="font-mono text-fg-2">gemini-...</code> directos con tu clave API. Siempre disponibles y muy rápidos (1–4 s en Flash Lite).
              </p>
            </div>
          </div>
        </SettingsSection>

        <SettingsSection tone="emerald" title={<SectionLabel icon={Wand2}>Perfiles rápidos de equipo</SectionLabel>} hint="Rellenan de una vez el modelo de todos los agentes. Después pulsa «Guardar».">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            {profileBtn({
              tone: "emerald",
              icon: Zap,
              title: "Automático gratis",
              sub: "Elige solo según el cupo disponible",
              onClick: () => {
                const fastMap: Record<string, string> = {};
                for (const id of Object.keys(ROLE_PROFILES)) fastMap[id] = "auto";
                setAgentModels(fastMap);
              },
            })}
            {profileBtn({
              tone: "amber",
              icon: Sparkles,
              title: "Puente Pro (agy)",
              sub: "Tu cupo Pro · 0 € de API",
              onClick: () => {
                const cliMap: Record<string, string> = {};
                for (const id of Object.keys(ROLE_PROFILES)) {
                  cliMap[id] = id === "orchestrator" || id === "engineer" ? "agy-cli/gemini-4-hydrogen-low" : "agy-cli/gemini-4-carbon-low";
                }
                setAgentModels(cliMap);
                setEngineerSdkModel("agy-cli/gemini-4-hydrogen-high");
              },
            })}
            {profileBtn({
              tone: "indigo",
              icon: KeyRound,
              title: "Híbrido con API",
              sub: "Hydrogen + Flash-Lite",
              onClick: () => {
                const proMap: Record<string, string> = {};
                for (const id of Object.keys(ROLE_PROFILES)) {
                  proMap[id] = id === "orchestrator" || id === "engineer" ? "gemini-4-hydrogen" : "gemini-3.1-flash-lite";
                }
                setAgentModels(proMap);
                setEngineerSdkModel("gemini-4-hydrogen");
              },
            })}
          </div>
        </SettingsSection>

        <SettingsSection
          tone="sky"
          title={<SectionLabel icon={Cpu}>Modelo y razonamiento por agente</SectionLabel>}
          hint="«Automático» sigue el sufijo del modelo (-low/-high)."
        >
          {/* Aviso: agentes en agy-cli con el puente apagado */}
          {!bridgeOnline && anyAgentUsesBridge && (
            <div data-kind="error" className="drw-note px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-ink-rose flex items-start gap-2">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
              <span>
                Hay agentes asignados a <code className="font-mono">agy-cli/...</code> mientras el puente está desconectado. Enciende{" "}
                <code className="font-mono">scripts/start_agy_bridge.ps1</code> o cámbialos a vía AI Studio.
              </span>
            </div>
          )}
          <div className="cfg-agents divide-y divide-fg/8 border-y border-fg/10">
            {Object.values(ROLE_PROFILES).map((prof) => {
              const selectId = `agent-model-${prof.id}`;
              const thinkId = `agent-thinking-${prof.id}`;
              const currentModel = agentModels[prof.id] || settings?.specialist_model || "gemini-3.1-flash-lite";
              const currentThinking = agentThinkingLevels[prof.id] || "auto";
              const usesBridge = isAgyBridgeModel(currentModel);
              const thinkingOverridden = currentThinking !== "auto";
              return (
                <div key={prof.id} className="cfg-agent py-3 space-y-2" data-tone={AGENT_TONE[prof.id] || "amber"}>
                  <label htmlFor={selectId} className="cursor-pointer min-w-0 block">
                    <div className="flex items-center gap-2 flex-wrap">
                      <AgentTitle name={prof.name} profession={prof.profession} color={agentColor(prof.id)} compact />
                      <span
                        className={`drw-pill text-[9.5px] px-1.5 py-0.5 rounded font-medium shrink-0 ${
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
                      <span className="block text-[11px] text-fg-2 mt-0.5">Chat y decisiones · el código usa el «Motor de código»</span>
                    )}
                  </label>

                  <div className="grid grid-cols-1 min-[430px]:grid-cols-[minmax(0,1fr)_auto] gap-2">
                    <select
                      id={selectId}
                      value={currentModel}
                      onChange={(e) => setAgentModels((prev) => ({ ...prev, [prof.id]: e.target.value }))}
                      title={modelLabel(currentModel)}
                      aria-label={`Modelo de ${prof.name}`}
                      style={{ backgroundColor: "var(--surface-select)" }}
                      className={selectCls}
                    >
                      {renderGroupedOptions(bridgeGeminiModels, bridgeClaudeModels, apiModels, "AI Studio · API directa (GEMINI_API_KEY)")}
                    </select>

                    <select
                      id={thinkId}
                      aria-label={`Razonamiento de ${prof.name}`}
                      title={`Razonamiento: ${thinkingLabel(currentThinking)}`}
                      value={currentThinking}
                      onChange={(e) => setAgentThinkingLevels((prev) => ({ ...prev, [prof.id]: e.target.value }))}
                      style={{ backgroundColor: "var(--surface-select)" }}
                      className={`drw-field min-h-[40px] border rounded-xl px-2.5 py-2 text-[13px] min-[430px]:w-[128px] shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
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
        </SettingsSection>
      </>
    ),

    sdk: (
      <>
        <SettingsSection
          tone="indigo"
          title={<SectionLabel icon={Code2}>Motor de código de Valencia</SectionLabel>}
          hint={
            <>
              A diferencia de los modelos de conversación, este ajuste elige el <strong className="text-fg">motor técnico</strong> con el que Valencia lee, analiza o modifica
              archivos del repositorio.
            </>
          }
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11px]">
            <div className="cfg-route p-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.04] flex items-start gap-2.5" data-tone="amber">
              <Sparkles className="w-3.5 h-3.5 text-ink-amber shrink-0 mt-0.5" aria-hidden="true" />
              <div>
                <span className="font-semibold text-ink-amber">Opción A · Puente agy Pro (agy-cli/…)</span>
                <p className="text-fg-2">
                  Delega la tarea al CLI de Antigravity en tu PC Windows con tu cuenta Pro (sin gastar clave de API ni el límite de 20 peticiones al día).
                </p>
              </div>
            </div>
            <div className="cfg-route p-3 rounded-xl border border-indigo-400/20 bg-indigo-500/[0.04] flex items-start gap-2.5" data-tone="indigo">
              <Code2 className="w-3.5 h-3.5 text-ink-indigo shrink-0 mt-0.5" aria-hidden="true" />
              <div>
                <span className="font-semibold text-ink-indigo">Opción B · Antigravity directo (gemini-4-hydrogen / 3.1-pro)</span>
                <p className="text-fg-2">
                  Ejecuta el motor dentro del servidor con <code className="font-mono">GEMINI_API_KEY</code> o <strong className="text-fg">Vertex Express</strong> si lo activas abajo.
                </p>
              </div>
            </div>
          </div>
        </SettingsSection>

        <SettingsSection tone="sky" title={<SectionLabel icon={Cpu}>Motor de ejecución</SectionLabel>}>
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <label htmlFor="engineer-sdk-model" className="text-xs font-medium text-fg">
              Motor de ejecución para Valencia
            </label>
            <span
              className={`drw-pill text-[11px] px-2 py-0.5 rounded-full font-medium ${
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
              {renderGroupedOptions(sdkBridgeGeminiModels, sdkBridgeClaudeModels, sdkDirectModels, "Antigravity directo · API / Vertex")}
            </select>
          ) : (
            <input
              id="engineer-sdk-model"
              type="text"
              value={engineerSdkModel}
              onChange={(e) => setEngineerSdkModel(e.target.value)}
              placeholder="Ej: agy-cli/gemini-4-hydrogen-high o gemini-4-hydrogen"
              style={{ backgroundColor: "var(--surface-select)" }}
              className="drw-field w-full min-h-[40px] rounded-xl border border-line px-3 py-2 text-[13px] font-mono-tabular text-fg placeholder:text-fg-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
            />
          )}

          <div className="flex items-center justify-between text-[11px]">
            <button
              type="button"
              onClick={() => setCustomSdkInput((v) => !v)}
              className="cfg-link min-h-[36px] text-ink-amber underline underline-offset-4 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
            >
              {customSdkInput ? "Volver al selector guiado" : "Escribir ID de modelo manualmente"}
            </button>
          </div>

          <div className="pt-2 space-y-1.5">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <span id="engineer-effort-label" className="text-xs font-medium text-fg">
                Razonamiento del motor
              </span>
              <span className="text-[11px] text-fg-2">
                {engineerSdkEffort === "auto" ? "Automático según el sufijo del modelo" : `Fijado en «${thinkingLabel(engineerSdkEffort)}»`}
              </span>
            </div>
            <div className="grid grid-cols-2 min-[430px]:grid-cols-4 gap-1.5" role="radiogroup" aria-labelledby="engineer-effort-label">
              {thinkingOptions.map((opt) => {
                const active = engineerSdkEffort === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => setEngineerSdkEffort(opt.id)}
                    className={`pressable ui-option cfg-effort min-h-[40px] px-2 py-1.5 rounded-xl border text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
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
            <div data-kind="error" className="drw-note px-3 py-2 rounded-xl border border-rose-400/35 bg-rose-500/10 text-[11px] text-ink-rose flex items-start gap-2">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
              <span>
                El puente <code className="font-mono">agy</code> está apagado en Windows: Valencia no podrá programar hasta que lances{" "}
                <code className="font-mono">scripts/start_agy_bridge.ps1</code>.
              </span>
            </div>
          )}
        </SettingsSection>

        <SettingsSection tone="rose" title={<SectionLabel icon={Zap}>Vertex Express</SectionLabel>}>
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
              className={`pressable drw-switch__track relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 disabled:opacity-40 disabled:cursor-not-allowed ${
                engineerUseVertex && !sdkUsesBridge ? "bg-accent/35 border-accent/60" : "bg-fg/10 border-line-strong"
              }`}
            >
              <span
                aria-hidden="true"
                className={`drw-switch__thumb inline-block h-4 w-4 transform rounded-full transition-transform duration-150 ${engineerUseVertex && !sdkUsesBridge ? "bg-accent" : "bg-fg-2"} ${
                  engineerUseVertex && !sdkUsesBridge ? "translate-x-5" : "translate-x-1"
                }`}
              />
            </button>
          </div>
        </SettingsSection>
      </>
    ),
  };

  return (
    <div className="cfg-panel drw-panel flex-1 min-h-0 flex flex-col" data-drawer="settings">
      <div ref={anchorRef}>
        {showHeader && (
          <DrawerHeader
            id="settings-drawer-title"
            icon={SettingsIcon}
            tint="amber"
            title="Configuración"
            subtitle="Apariencia, asistente, avisos, modelos de IA y motor de código"
            onClose={onClose}
            popout="settings"
          />
        )}
      </div>

      <div className="cfg-shell flex-1 min-h-0 flex flex-col">
        <SettingsNav items={TABS} value={activeTab} onChange={setActiveTab} label="Secciones de configuración" />

        <form
          onSubmit={handleApply}
          id="settings-drawer-form"
          role="tabpanel"
          aria-labelledby={`cfg-tab-${activeTab}`}
          data-tab={activeTab}
          data-tone={TAB_TONE[activeTab]}
          className="cfg-body drw-body flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-6"
        >
          <div id="cfg-tabpanel" className="cfg-tabpanel space-y-6">
            {tabs[activeTab]}
          </div>
        </form>
      </div>

      <div className="cfg-footer px-4 sm:px-6 py-3 border-t border-line flex items-center justify-between gap-3 shrink-0">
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
    </div>
  );
};

export const SettingsDrawer: React.FC<SettingsDrawerProps> = ({ open, settings, onSave, onRefreshQuotas, onClose }) => (
  <DrawerShell open={open} onClose={onClose} labelledBy="settings-drawer-title" maxWidthClass="max-w-2xl">
    <SettingsPanel open={open} settings={settings} onSave={onSave} onRefreshQuotas={onRefreshQuotas} onClose={onClose} />
  </DrawerShell>
);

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
