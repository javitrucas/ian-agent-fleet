import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import { MarkdownContent } from "./components/MarkdownContent";
import {
  Activity,
  AppWindow,
  RefreshCw,
  Bell,
  Bot,
  CalendarDays,
  Clock,
  NotebookPen,
  Settings as SettingsIcon,
  Wrench,
  HeartPulse,
  BookOpen,
  Calendar,
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  Copy,
  LayoutGrid,
  Loader2,
  MessageSquare,
  PanelLeft,
  Paperclip,
  Phone,
  PhoneOff,
  Plus,
  Search,
  Send,
  SlidersHorizontal,
  Square,
  Volume2,
  VolumeX,
  Wallet,
  X,
} from "lucide-react";
import { AgentTitle } from "./components/AgentTitle";
import type { CalendarViewMode } from "./components/CalendarDrawer";
import { AgentSwarmLayer } from "./components/AgentSwarmLayer";
import { IanFace, ROLE_PROFILES, type AvatarRole, type SubagentOrbItem } from "./components/IanFace";
import { InlineChatVisual } from "./components/InlineChatVisual";
import { usePresence } from "./components/uiMotion";
import { useChatStream } from "./hooks/useChatStream";
import { useAgentLife } from "./utils/agentLife";
import { LiveCallController } from "./utils/liveCallAudio";
import { BrowserStatusPill } from "./components/BrowserStatusPill";
import { syncLocationIfGranted } from "./utils/clientLocation";
import { plural } from "./utils/format";
import { OPEN_NOTE_EVENT, currentNotePath, noteHref, usePage, useShowSubagents, type AppPage } from "./utils/route";
import { PopoutProvider, WindowLayer, useWindows, type PopOutId, type WinRect, type WindowSpec } from "./components/windows";
import { AgentDetailWindow } from "./components/windows/AgentDetailWindow";
import { IconButton } from "./components/ui/kit";
import { agentProfile } from "./utils/agents";
import { LiveCallScreen } from "./components/chat/LiveCallScreen";
import { VoiceNoteRecorder } from "./components/chat/VoiceNoteRecorder";
import { ConfirmationCard } from "./components/chat/ConfirmationCard";
import { ComposerAssistMenu, parseCommand, useComposerAssist, type ChatCommandId } from "./components/chat/ComposerAssist";
import { ConversationSidebar } from "./components/chat/ConversationSidebar";
import { QuickActions } from "./components/chat/QuickActions";
import { SuggestionChips } from "./components/chat/SuggestionChips";
import { TurnSummary } from "./components/chat/TurnSummary";
import { MiniOrb } from "./components/chat/MiniOrb";
import { ConversationMenu } from "./components/chat/ConversationMenu";
import { MENTIONABLE_AGENTS, mentionHandle } from "./components/chat/agentMeta";
import { MobileTabBar } from "./components/MobileTabBar";
import { CommandPalette } from "./components/shell/CommandPalette";
import { Mola } from "./components/shell/Mola";
import { SkinBackdrop } from "./components/shell/SkinBackdrop";
import { ShowRemote } from "./components/shell/ShowRemote";
import { DesktopNav, BellButton, SEARCH_SHORTCUT } from "./components/shell/DesignNav";
import { FloatingStage } from "./components/shell/FloatingStage";
import { NAV, navIcon, navLabel, TEATRO_MENU_GROUPS, type NavEntry } from "./components/shell/navModel";
import { useAppearanceAttrs } from "./components/shell/useDesign";
import { applyAppearance } from "./utils/design";
import type {
  AgentDetailResponse,
  AvatarState,
  BackendOverviewResponse,
  CalendarEventItem,
  CalendarResponse,
  ChatConversationItem,
  ChatHistoryResponse,
  ChatMessageRecord,
  DesignBase,
  DesignId,
  DrawerKind,
  FinancesDashboardResponse,
  LiveAgentJob,
  LiveAgentsSnapshot,
  LiveStepItem,
  NotificationsResponse,
  PendingConfirmation,
  RuntimeSettingsResponse,
  ThemeId,
  VisualArtifactItem,
} from "./types";

const AgentInspectorModal = lazy(() =>
  import("./components/AgentInspectorModal").then((m) => ({ default: m.AgentInspectorModal })),
);
const BackendDrawer = lazy(() =>
  import("./components/BackendDrawer").then((m) => ({ default: m.BackendDrawer })),
);
const CalendarDrawer = lazy(() =>
  import("./components/CalendarDrawer").then((m) => ({ default: m.CalendarDrawer })),
);
const FinancesDrawer = lazy(() =>
  import("./components/FinancesDrawer").then((m) => ({ default: m.FinancesDrawer })),
);
const NotesPage = lazy(() => import("./pages/NotesPage").then((m) => ({ default: m.NotesPage })));
const NotificationsDrawer = lazy(() =>
  import("./components/NotificationsDrawer").then((m) => ({ default: m.NotificationsDrawer })),
);
const SchedulesDrawer = lazy(() =>
  import("./components/SchedulesDrawer").then((m) => ({ default: m.SchedulesDrawer })),
);
const WorkshopDrawer = lazy(() =>
  import("./components/WorkshopDrawer").then((m) => ({ default: m.WorkshopDrawer })),
);
const SettingsDrawer = lazy(() =>
  import("./components/SettingsDrawer").then((m) => ({ default: m.SettingsDrawer })),
);
const AgentsPage = lazy(() => import("./pages/AgentsPage").then((m) => ({ default: m.AgentsPage })));
const SystemPage = lazy(() => import("./pages/SystemPage").then((m) => ({ default: m.SystemPage })));
// Contenidos reutilizables de cada cajón: los usan las ventanas flotantes (escritorio).
const CalendarPanel = lazy(() => import("./components/life/CalendarPanel").then((m) => ({ default: m.CalendarPanel })));
const FinancesPanel = lazy(() => import("./components/life/FinancesPanel").then((m) => ({ default: m.FinancesPanel })));
const NotificationsPanel = lazy(() => import("./components/NotificationsDrawer").then((m) => ({ default: m.NotificationsPanel })));
const SchedulesPanel = lazy(() => import("./components/SchedulesDrawer").then((m) => ({ default: m.SchedulesPanel })));
const WorkshopPanel = lazy(() => import("./components/WorkshopDrawer").then((m) => ({ default: m.WorkshopPanel })));
const BackendPanel = lazy(() => import("./components/BackendDrawer").then((m) => ({ default: m.BackendPanel })));
const SettingsPanel = lazy(() => import("./components/SettingsDrawer").then((m) => ({ default: m.SettingsPanel })));
const LifePage = lazy(() => import("./pages/LifePage").then((m) => ({ default: m.LifePage })));
const VisualArtifactModal = lazy(() =>
  import("./components/VisualArtifactModal").then((m) => ({ default: m.VisualArtifactModal })),
);

const DEFAULT_WEB_SESSION_ID = "web:local";

/** Tamaño inicial de cada ventana (luego se recuerda el que dejes). */
const WINDOW_SIZES: Record<PopOutId, Partial<WinRect>> = {
  calendar: { w: 960, h: 640 },
  finances: { w: 940, h: 660 },
  notes: { w: 1040, h: 660 },
  notifications: { w: 600, h: 640 },
  schedules: { w: 720, h: 620 },
  workshop: { w: 960, h: 640 },
  backend: { w: 780, h: 660 },
  settings: { w: 840, h: 660 },
  system: { w: 1000, h: 660 },
  agent: { w: 820, h: 660 },
};

// The views menu is split by purpose: your life vs. the app/fleet itself. Notes are a page (top nav);
// notifications live behind the bell.
const DRAWER_MENU_GROUPS = [
  {
    id: "personal",
    label: "Personal",
    items: [
      { id: "calendar", label: "Calendario", icon: CalendarDays },
      { id: "finances", label: "Finanzas", icon: Wallet },
    ],
  },
  {
    id: "app",
    label: "Ian por dentro",
    items: [
      { id: "schedules", label: "Tareas programadas", icon: Clock },
      { id: "workshop", label: "Taller de Valencia", icon: Wrench },
      { id: "backend", label: "Sistema y costes", icon: Activity },
      { id: "settings", label: "Configuración", icon: SettingsIcon },
    ],
  },
] as const;

const PAGE_TABS: ReadonlyArray<{ id: AppPage; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { id: "chat", label: "Chat", icon: MessageSquare },
  { id: "notes", label: "Notas", icon: NotebookPen },
  { id: "life", label: "Vida", icon: HeartPulse },
  { id: "agents", label: "Agentes", icon: Bot },
  { id: "system", label: "Sistema", icon: SlidersHorizontal },
];

const LOCATION_SYNC_MS = 30 * 60 * 1000;

/** Ancho por defecto del escenario por diseño: Teatro 34 %, Visión ≈ 36 %, Juguete 5fr/7fr (41,7 %). */
const STAGE_DEFAULT_PCT: Record<DesignBase, number> = { teatro: 34, vision: 36, juguete: 41.7 };
const stageWidthKey = (d: DesignBase) => (d === "teatro" ? "ian_stage_width_pct" : `ian_stage_width_pct.${d}`);
function readStageWidth(d: DesignBase): number {
  try {
    const raw = window.localStorage.getItem(stageWidthKey(d));
    const parsed = raw ? Number(raw) : STAGE_DEFAULT_PCT[d];
    return Number.isFinite(parsed) ? Math.max(20, Math.min(64, parsed)) : STAGE_DEFAULT_PCT[d];
  } catch {
    return STAGE_DEFAULT_PCT[d];
  }
}

function getSpanishGreeting(): string {
  const h = new Date().getHours();
  if (h >= 6 && h < 13) return "Buenos días, Javi.";
  if (h >= 13 && h < 21) return "Buenas tardes, Javi.";
  return "Buenas noches, Javi.";
}

function toIsoStartEnd(view: CalendarViewMode, anchor: Date): { start: string; end: string } {
  const y = anchor.getFullYear();
  const m = anchor.getMonth();
  const d = anchor.getDate();

  if (view === "day") {
    const s = new Date(y, m, d, 0, 0, 0);
    const e = new Date(y, m, d, 23, 59, 59);
    return { start: s.toISOString(), end: e.toISOString() };
  }
  if (view === "week") {
    const diff = (anchor.getDay() + 6) % 7;
    const s = new Date(y, m, d - diff, 0, 0, 0);
    const e = new Date(s);
    e.setDate(s.getDate() + 6);
    e.setHours(23, 59, 59, 999);
    return { start: s.toISOString(), end: e.toISOString() };
  }
  if (view === "year") {
    const s = new Date(y, 0, 1, 0, 0, 0);
    const e = new Date(y, 11, 31, 23, 59, 59);
    return { start: s.toISOString(), end: e.toISOString() };
  }
  // Month view (pad to cover 6-week calendar grid)
  const s = new Date(y, m, 1 - 7, 0, 0, 0);
  const e = new Date(y, m + 1, 7, 23, 59, 59);
  return { start: s.toISOString(), end: e.toISOString() };
}

interface ChatMessageBubbleProps {
  message: ChatMessageRecord;
  showContextBoundary: boolean;
  maxHistoryContext: number;
  onPlayVoice: (text: string, audioB64: string, audioMime: string, agentsUsed: string[]) => void;
  onOpenVisual: (artifact: VisualArtifactItem) => void;
  onOpenNote: (path: string) => void;
  onOpenCalendar: () => void;
}

const ChatMessageBubble: React.FC<ChatMessageBubbleProps> = React.memo(
  ({ message: m, showContextBoundary, maxHistoryContext, onPlayVoice, onOpenVisual, onOpenNote, onOpenCalendar }) => {
    const prof = m.agent_id
      ? ROLE_PROFILES[m.agent_id as keyof typeof ROLE_PROFILES] || ROLE_PROFILES.orchestrator
      : ROLE_PROFILES.orchestrator;

    return (
      <div
        className={`chat-message-item chat-msg chat-msg--${m.role === "user" ? "user" : "assistant"} space-y-2 rounded-2xl transition-shadow duration-500`}
        data-message-id={String(m.id)}
        data-agent-tint={m.role === "user" ? undefined : prof.id}
      >
        {showContextBoundary && (
          <div className="flex items-center gap-2 py-1 text-[10px] text-ink-sky uppercase tracking-wider">
            <span className="flex-1 h-px bg-accent/20" />
            <span>Contexto activo del agente (últimos {maxHistoryContext})</span>
            <span className="flex-1 h-px bg-accent/20" />
          </div>
        )}

        <div className={`flex ${m.role === "user" ? "flex-col items-end" : "items-start gap-2.5"}`}>
          {m.role === "assistant" && (
            <span className="hidden sm:inline-flex mt-1">
              <MiniOrb agentId={prof.id} size={32} />
            </span>
          )}
          <div
            data-agent-result-anchor={m.role === "assistant" ? "" : undefined}
            className={`chat-bubble ${
              m.role === "user"
                ? "max-w-[82%] bg-accent/15 border border-accent/25 rounded-2xl rounded-br-md px-4 py-2.5 text-sm text-fg"
                : "flex-1 min-w-0 bg-fg/[0.03] border border-fg/8 border-l-2 rounded-2xl rounded-tl-md px-4 sm:px-5 py-3.5 text-sm text-fg"
            } ${m.in_active_context ? "" : "opacity-60"}`}
            style={m.role === "assistant" ? { borderLeftColor: prof.color } : undefined}
          >
            <div className="flex items-center justify-between gap-3 mb-1.5">
              {m.role === "user" ? (
                <span className="text-[10.5px] text-ink-sky font-medium">
                  Tú {m.is_voice ? "· Voz" : ""}
                </span>
              ) : (
                <div className="flex items-center gap-2 flex-wrap">
                  <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
                  {(() => {
                    const helpers = Array.from(new Set(m.agents_used || [])).filter(
                      (a) => a !== prof.id && a !== "orchestrator" && a in ROLE_PROFILES,
                    );
                    if (helpers.length === 0) return null;
                    return (
                      <span className="inline-flex items-center gap-1 text-[10.5px] text-fg-3">
                        con
                        <span className="inline-flex -space-x-1.5">
                          {helpers.map((a) => (
                            <MiniOrb key={a} agentId={a} size={18} />
                          ))}
                        </span>
                      </span>
                    );
                  })()}
                </div>
              )}

              {m.audio_b64 && m.audio_mime && (
                <button
                  type="button"
                  onClick={() =>
                    onPlayVoice(m.content, m.audio_b64!, m.audio_mime!, m.agents_used || [prof.id])
                  }
                  aria-label="Reproducir respuesta de voz"
                  className="pressable text-[10px] text-fg-2 hover:text-ink-sky flex items-center gap-1 rounded p-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                  title="Reproducir voz"
                >
                  <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              )}
            </div>

            {m.role === "user" ? (
              <p className="whitespace-pre-wrap leading-relaxed">{m.content}</p>
            ) : (
              <MarkdownContent content={m.content} />
            )}

            {m.visual_artifacts && m.visual_artifacts.length > 0 && (
              <div className="space-y-3">
                {m.visual_artifacts.map((art) => (
                  <InlineChatVisual key={art.artifact_id} artifact={art} onExpand={onOpenVisual} />
                ))}
              </div>
            )}

            {m.role === "assistant" && (
              <>
                <QuickActions message={m} onOpenNote={onOpenNote} onOpenCalendar={onOpenCalendar} />
                <TurnSummary message={m} />
              </>
            )}
          </div>
        </div>
      </div>
    );
  },
);

export function App() {
  const [avatarState, setAvatarState] = useState<AvatarState>("idle");
  const [activeAgents, setActiveAgents] = useState<string[]>([]);
  const [activeToolLabel, setActiveToolLabel] = useState<string | null>(null);
  const [processSteps, setProcessSteps] = useState<LiveStepItem[]>([]);
  const [thinkingElapsedSec, setThinkingElapsedSec] = useState(0);
  const [liveJobsSnap, setLiveJobsSnap] = useState<LiveAgentsSnapshot>({ running: [], recent: [] });
  const [sseSubagents, setSseSubagents] = useState<SubagentOrbItem[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [lastFailedText, setLastFailedText] = useState<string | null>(null);

  const [inputText, setInputText] = useState("");
  const [activeSessionId, setActiveSessionId] = useState<string>(() => {
    try {
      const saved = window.localStorage.getItem("ian_active_session_id");
      return saved && saved.startsWith("web:") ? saved : DEFAULT_WEB_SESSION_ID;
    } catch {
      return DEFAULT_WEB_SESSION_ID;
    }
  });
  const [conversations, setConversations] = useState<ChatConversationItem[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [isPhone, setIsPhone] = useState(() => typeof window !== "undefined" && window.matchMedia("(max-width: 767px)").matches);
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 767px)");
    const on = () => setIsPhone(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  const [searchFocusToken, setSearchFocusToken] = useState(0);
  const [chatNotice, setChatNotice] = useState<string | null>(null);
  const scrollTargetRef = useRef<{ sid: string; id: string; expanded: boolean } | null>(null);
  const [messages, setMessages] = useState<ChatMessageRecord[]>([]);
  const [maxHistoryContext, setMaxHistoryContext] = useState(12);
  const [pendingConfs, setPendingConfs] = useState<PendingConfirmation[]>([]);

  const activeSessionRef = useRef(activeSessionId);
  activeSessionRef.current = activeSessionId;

  const [openDrawer, setOpenDrawer] = useState<DrawerKind>(null);
  // Ventanas flotantes (escritorio): un panel puede vivir en su cajón o en una ventana, nunca en las dos.
  const wins = useWindows();
  const winsRef = useRef(wins);
  winsRef.current = wins;
  const popOutImplRef = useRef<(id: PopOutId, arg?: string) => void>(() => undefined);
  const popOut = useCallback((id: PopOutId, arg?: string) => popOutImplRef.current(id, arg), []);
  const notesInitialPathRef = useRef<string | null>(null);
  // Las ventanas llaman SIEMPRE a la última versión de estos renderizadores (nunca a la del render en que se abrieron).
  const renderWindowRef = useRef<(id: PopOutId, arg?: string) => React.ReactNode>(() => null);
  const windowActionsRef = useRef<(id: PopOutId) => React.ReactNode>(() => null);
  /** El panel está abierto en su cajón o en una ventana (para refrescar sus datos tras un turno del chat). */
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const panelOpen = useCallback((kind: PopOutId) => openDrawerRef.current === kind || winsRef.current.isOpen(kind), []);
  const [menuOpen, setMenuOpen] = useState(false);
  const [page, setPage] = usePage();
  const [showSubagents, setShowSubagents] = useShowSubagents();

  // Keep Ian's idea of "where Javi is" fresh (Cork, Granada…) without ever prompting:
  // only when geolocation was already granted; the chat still asks when a message needs it.
  useEffect(() => {
    syncLocationIfGranted();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") syncLocationIfGranted();
    }, LOCATION_SYNC_MS);
    return () => window.clearInterval(id);
  }, []);

  // Settings & theme
  const [runtimeSettings, setRuntimeSettings] = useState<RuntimeSettingsResponse | null>(null);

  // Modals (Agent Inspector & Natalia Fullscreen Lightbox)
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorLoading, setInspectorLoading] = useState(false);
  const [inspectedAgent, setInspectedAgent] = useState<AgentDetailResponse | null>(null);
  const [fullscreenVisual, setFullscreenVisual] = useState<VisualArtifactItem | null>(null);

  // Drawer states
  const [calendarData, setCalendarData] = useState<CalendarResponse | null>(null);
  const [calendarLoading, setCalendarLoading] = useState(false);
  const [calendarView, setCalendarView] = useState<CalendarViewMode>("month");
  const [calendarAnchor, setCalendarAnchor] = useState<Date>(() => new Date());


  const [financesData, setFinancesData] = useState<FinancesDashboardResponse | null>(null);
  const [financesLoading, setFinancesLoading] = useState(false);
  const [selectedMonth, setSelectedMonth] = useState("");

  const [backendData, setBackendData] = useState<BackendOverviewResponse | null>(null);
  const [backendLoading, setBackendLoading] = useState(false);

  const [notificationsData, setNotificationsData] = useState<NotificationsResponse | null>(null);
  const [notificationsLoading, setNotificationsLoading] = useState(false);

  // Live Call Mode (VAD continuous hands-free conversation; voice level updated via DOM refs)
  const [callActive, setCallActive] = useState(false);
  const [callSpeakingDetected, setCallSpeakingDetected] = useState(false);
  const [callSpeechSec, setCallSpeechSec] = useState(0);
  const [callMicLabel, setCallMicLabel] = useState<string>("");
  const [callHint, setCallHint] = useState<string | null>(null);

  const menuRef = useRef<HTMLDivElement | null>(null);
  const menuTriggerRef = useRef<HTMLButtonElement | null>(null);
  const chatScrollRef = useRef<HTMLDivElement | null>(null);
  const audioPlayerRef = useRef<HTMLAudioElement | null>(null);
  const speakingTimeoutRef = useRef<number | null>(null);
  const auraRef = useRef<HTMLDivElement | null>(null);
  const voiceEnergyRef = useRef<number>(0);
  const voiceBarRefs = useRef<Array<HTMLDivElement | null>>([]);

  // Stable refs for callbacks & abort controllers
  const callActiveRef = useRef(false);
  callActiveRef.current = callActive;
  const avatarStateRef = useRef(avatarState);
  avatarStateRef.current = avatarState;
  const openDrawerRef = useRef(openDrawer);
  openDrawerRef.current = openDrawer;
  const calendarViewRef = useRef(calendarView);
  calendarViewRef.current = calendarView;
  const calendarAnchorRef = useRef(calendarAnchor);
  calendarAnchorRef.current = calendarAnchor;
  const selectedMonthRef = useRef(selectedMonth);
  selectedMonthRef.current = selectedMonth;

  const calendarAbortRef = useRef<AbortController | null>(null);
  const financesAbortRef = useRef<AbortController | null>(null);

  const liveCallRef = useRef<LiveCallController | null>(null);
  const callStartingRef = useRef(false);
  const callBusySendingRef = useRef(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const composerInputRef = useRef<HTMLInputElement | null>(null);
  const [livePanelOpen, setLivePanelOpen] = useState(false);
  const [pendingMediaFile, setPendingMediaFile] = useState<File | null>(null);

  // Presence states for animated dropdown and backdrop
  const menuPresence = usePresence(menuOpen, 160);
  const backdropPresence = usePresence(openDrawer !== null, 220);

  // Resizable split between Left Living Fleet Stage & Chat Column (persisted per browser)
  const workspaceRef = useRef<HTMLDivElement | null>(null);
  const chatSectionRef = useRef<HTMLElement | null>(null);

  const agentLife = useAgentLife();
  const [swarmLanesOk, setSwarmLanesOk] = useState(false);
  const [swarmRoles, setSwarmRoles] = useState<string[]>([]);
  const { design, designId, skin, theme: themeId } = useAppearanceAttrs();
  // Ancho del escenario (% del área de trabajo): cada diseño tiene su valor por defecto y lo recuerda aparte.
  const [stageWidths, setStageWidths] = useState<Record<DesignBase, number>>(() => ({
    teatro: readStageWidth("teatro"),
    vision: readStageWidth("vision"),
    juguete: readStageWidth("juguete"),
  }));
  const stageWidthPct = stageWidths[design];
  const setStageWidthPct = useCallback(
    (next: number | ((prev: number) => number)) => {
      setStageWidths((w) => {
        const value = typeof next === "function" ? next(w[design]) : next;
        return { ...w, [design]: value };
      });
    },
    [design],
  );
  const [isResizingStage, setIsResizingStage] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

  useEffect(() => {
    if (!isResizingStage) return;
    const onMove = (e: PointerEvent) => {
      const box = workspaceRef.current?.getBoundingClientRect();
      if (!box || box.width <= 0) return;
      const pct = ((e.clientX - box.left) / box.width) * 100;
      const clamped = Math.max(20, Math.min(64, Math.round(pct * 10) / 10));
      setStageWidthPct(clamped);
    };
    const onUp = () => {
      setIsResizingStage(false);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [isResizingStage]);

  useEffect(() => {
    if (isResizingStage) return;
    try {
      window.localStorage.setItem(stageWidthKey(design), String(stageWidthPct));
    } catch {
      // ignore storage errors
    }
  }, [stageWidthPct, isResizingStage, design]);

  // Apply design + theme (data-design / data-theme / data-scheme, theme-color and local cache).
  useEffect(() => {
    if (!runtimeSettings) return;
    applyAppearance(runtimeSettings.design, runtimeSettings.theme);
  }, [runtimeSettings?.design, runtimeSettings?.theme]);

  const fetchConversations = useCallback(async () => {
    try {
      const res = await fetch("/api/conversations");
      if (res.ok) {
        const data = await res.json();
        setConversations(Array.isArray(data.conversations) ? data.conversations : []);
      }
    } catch {
      // ignore offline
    }
  }, []);

  const fetchChatHistory = useCallback(async (sid = activeSessionRef.current, limit = 80) => {
    try {
      const res = await fetch(`/api/chat/history?session_id=${encodeURIComponent(sid)}&limit=${limit}`);
      if (res.ok) {
        const data: ChatHistoryResponse = await res.json();
        setMessages(data.messages || []);
        setMaxHistoryContext(data.max_history_messages || 12);
      }
    } catch {
      // ignore initial offline error
    }
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem("ian_active_session_id", activeSessionId);
    } catch {
      // ignore storage failure
    }
    fetchChatHistory(activeSessionId);
    // Restore pending confirmations so their cards survive reloads / switching threads.
    const ctrl = new AbortController();
    fetch(`/api/confirmations?session_id=${encodeURIComponent(activeSessionId)}`, { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data && Array.isArray(data.pending) && activeSessionRef.current === activeSessionId) {
          setPendingConfs(data.pending);
        }
      })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [activeSessionId, fetchChatHistory]);

  const fetchSettings = useCallback(async (refreshUsage = false) => {
    try {
      const url = refreshUsage ? "/api/settings?refresh_usage=1" : "/api/settings";
      const res = await fetch(url);
      if (res.ok) {
        const cfg: RuntimeSettingsResponse = await res.json();
        setRuntimeSettings(cfg);
        setMaxHistoryContext(cfg.max_history_messages);
      }
    } catch {
      // ignore
    }
  }, []);

  const fetchNotifications = useCallback(async () => {
    setNotificationsLoading(true);
    try {
      const res = await fetch("/api/notifications");
      if (res.ok) setNotificationsData(await res.json());
    } catch {
      // ignore offline
    } finally {
      setNotificationsLoading(false);
    }
  }, []);

  const fetchLiveAgents = useCallback(async () => {
    try {
      const res = await fetch(`/api/agents/live?session_id=${encodeURIComponent(activeSessionRef.current)}`);
      if (res.ok) {
        const snap: LiveAgentsSnapshot = await res.json();
        setLiveJobsSnap(snap);
      }
    } catch {
      // ignore offline
    }
  }, []);

  useEffect(() => {
    fetchSettings();
    fetchConversations();
    fetchNotifications();
    fetchLiveAgents();
    const timer = window.setInterval(fetchNotifications, 30000);
    return () => window.clearInterval(timer);
  }, [fetchSettings, fetchConversations, fetchNotifications, fetchLiveAgents]);

  // Fast live polling while any agent/background worker is active
  const isBusyState = avatarState === "thinking" || avatarState === "working";
  const hasRunningJobs = isBusyState || liveJobsSnap.running.length > 0;
  useEffect(() => {
    if (!hasRunningJobs) return;
    fetchLiveAgents();
    const id = window.setInterval(fetchLiveAgents, 1800);
    return () => window.clearInterval(id);
  }, [hasRunningJobs, fetchLiveAgents]);

  useEffect(() => {
    if (!isBusyState) {
      setThinkingElapsedSec(0);
      return;
    }
    const startedAt = Date.now();
    const id = window.setInterval(() => {
      setThinkingElapsedSec(Math.floor((Date.now() - startedAt) / 1000));
    }, 500);
    return () => window.clearInterval(id);
  }, [isBusyState]);

  // Auto-scroll central conversation stream
  useEffect(() => {
    if (scrollTargetRef.current) return; // a search result is about to be scrolled into view
    if (chatScrollRef.current) {
      chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
    }
  }, [messages, processSteps, avatarState, pendingConfs]);

  const stopAudioPlayback = useCallback((resumeCallIfActive = true) => {
    if (audioPlayerRef.current) {
      audioPlayerRef.current.pause();
      audioPlayerRef.current = null;
    }
    if (speakingTimeoutRef.current) {
      window.clearTimeout(speakingTimeoutRef.current);
      speakingTimeoutRef.current = null;
    }
    if (resumeCallIfActive && callActiveRef.current) {
      setAvatarState("listening");
    } else if (avatarStateRef.current === "speaking") {
      setAvatarState("idle");
      setActiveAgents([]);
    }
  }, []);

  // Global Escape (for voice / dropdown) + outside click for dropdown
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (avatarStateRef.current === "speaking") {
          stopAudioPlayback(true);
          return;
        }
        if (menuOpen) {
          setMenuOpen(false);
          menuTriggerRef.current?.focus();
        }
      }
    };
    const onPointerDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("mousedown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("mousedown", onPointerDown);
    };
  }, [menuOpen, stopAudioPlayback]);

  // Focus first item when dropdown opens
  useEffect(() => {
    if (!menuOpen) return;
    const raf = window.requestAnimationFrame(() => {
      const first = menuRef.current?.querySelector<HTMLButtonElement>('[role="menuitem"]');
      first?.focus();
    });
    return () => window.cancelAnimationFrame(raf);
  }, [menuOpen]);

  const playReplyVoice = useCallback(
    (
      replyText: string,
      audioB64?: string | null,
      audioMime?: string | null,
      replyAgents?: string[],
    ) => {
      stopAudioPlayback(false);
      const specialists = (replyAgents || []).filter((a) => a && a !== "orchestrator");
      setActiveAgents(specialists.length > 0 ? specialists : ["orchestrator"]);

      const finish = () => {
        if (callActiveRef.current) {
          setAvatarState("listening");
          setActiveAgents([]);
        } else {
          setAvatarState("idle");
          setActiveAgents([]);
        }
      };

      if (audioB64 && audioMime) {
        const audio = new Audio(`data:${audioMime};base64,${audioB64}`);
        audioPlayerRef.current = audio;
        setAvatarState("speaking");
        audio.onended = finish;
        audio.onerror = finish;
        audio.play().catch(finish);
        return;
      }

      // Sin audio no hay voz que reproducir: antes se simulaba "Hablando" (con botón "Cortar voz")
      // durante 1,8-4,5 s aunque no sonara nada. Volvemos directamente al reposo.
      void replyText;
      finish();
    },
    [stopAudioPlayback],
  );

  // Drawer data fetchers with abort guards
  const fetchCalendar = useCallback(async (view = calendarViewRef.current, anchor = calendarAnchorRef.current) => {
    calendarAbortRef.current?.abort();
    const ctrl = new AbortController();
    calendarAbortRef.current = ctrl;
    setCalendarLoading(true);
    try {
      const { start, end } = toIsoStartEnd(view, anchor);
      const res = await fetch(
        `/api/calendar?start=${encodeURIComponent(start)}&end=${encodeURIComponent(
          end,
        )}&max_results=250&session_id=${encodeURIComponent(activeSessionRef.current)}`,
        { signal: ctrl.signal },
      );
      if (res.ok) setCalendarData(await res.json());
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        // leave prior data intact
      }
    } finally {
      if (calendarAbortRef.current === ctrl) setCalendarLoading(false);
    }
  }, []);

  /** Notes are a page now (#/notas/<nota>); anything that "opens a note" navigates there. */
  const selectNote = useCallback((path?: string) => {
    setMenuOpen(false);
    setOpenDrawer(null);
    // Con las Notas sacadas a una ventana, se abre ahí (sin cambiar de página).
    if (winsRef.current.isOpen("notes")) {
      winsRef.current.focusWindow("notes");
      if (path) window.dispatchEvent(new CustomEvent(OPEN_NOTE_EVENT, { detail: path }));
      return;
    }
    window.location.hash = path ? noteHref(path) : "#/notas";
  }, []);

  const fetchFinances = useCallback(async (month = selectedMonthRef.current) => {
    financesAbortRef.current?.abort();
    const ctrl = new AbortController();
    financesAbortRef.current = ctrl;
    setFinancesLoading(true);
    try {
      const res = await fetch(`/api/finances?month=${encodeURIComponent(month)}`, { signal: ctrl.signal });
      if (res.ok) {
        const payload: FinancesDashboardResponse = await res.json();
        setFinancesData(payload);
        if (!selectedMonthRef.current && payload.selected_month) {
          setSelectedMonth(payload.selected_month);
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        // ignore
      }
    } finally {
      if (financesAbortRef.current === ctrl) setFinancesLoading(false);
    }
  }, []);

  const fetchBackend = useCallback(async () => {
    setBackendLoading(true);
    try {
      const res = await fetch("/api/backend/overview");
      if (res.ok) setBackendData(await res.json());
    } finally {
      setBackendLoading(false);
    }
  }, []);

  const openAgentInspector = useCallback(async (agentId: string) => {
    setInspectorOpen(true);
    setInspectorLoading(true);
    setInspectedAgent(null);
    try {
      const res = await fetch(`/api/agents/${encodeURIComponent(agentId)}`);
      if (res.ok) setInspectedAgent(await res.json());
    } finally {
      setInspectorLoading(false);
    }
  }, []);

  /** Model / thinking control used by the Agentes page detail view. */
  const updateAgentControl = useCallback(
    async (agentId: string, updates: { model?: string; thinkingLevel?: string }) => {
      const patchBody: Record<string, unknown> = {};
      if (updates.model) patchBody.agent_models = { [agentId]: updates.model };
      if (updates.thinkingLevel) patchBody.agent_thinking_levels = { [agentId]: updates.thinkingLevel };
      const res = await fetch("/api/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patchBody),
      });
      if (res.ok) setRuntimeSettings((await res.json()) as RuntimeSettingsResponse);
    },
    [],
  );

  const inspectedId = inspectedAgent?.id || null;
  const inspectorNeedsLivePoll =
    inspectorOpen &&
    inspectedId !== null &&
    (avatarState === "thinking" ||
      (inspectedAgent?.running_jobs?.length || 0) > 0 ||
      liveJobsSnap.running.length > 0);

  useEffect(() => {
    if (!inspectorNeedsLivePoll || !inspectedId) return;
    const id = window.setInterval(async () => {
      try {
        const res = await fetch(`/api/agents/${encodeURIComponent(inspectedId)}`);
        if (res.ok) setInspectedAgent(await res.json());
      } catch {
        // ignore transient errors while polling
      }
    }, 1500);
    return () => window.clearInterval(id);
  }, [inspectorNeedsLivePoll, inspectedId]);

  const toggleDrawer = (kind: Exclude<DrawerKind, null>) => {
    setMenuOpen(false);
    if (kind === "notes") {
      selectNote();
      return;
    }
    // Ya está sacado a una ventana: se enfoca en vez de abrir el cajón.
    if (wins.isOpen(kind)) {
      wins.focusWindow(kind);
      return;
    }
    if (openDrawer === kind) {
      setOpenDrawer(null);
      return;
    }
    setOpenDrawer(kind);
    if (kind === "calendar") fetchCalendar(calendarView, calendarAnchor);
    if (kind === "finances") fetchFinances(selectedMonth);
    if (kind === "backend") fetchBackend();
    if (kind === "settings") fetchSettings();
    if (kind === "notifications") fetchNotifications();
  };

  // Tapping a push notification opens the app on "#/chat?avisos=1": show the inbox.
  useEffect(() => {
    const openInbox = () => {
      if (!window.location.hash.includes("avisos=1")) return;
      window.history.replaceState(null, "", window.location.pathname + window.location.hash.replace(/[?&]avisos=1/, ""));
      setPage("chat");
      if (winsRef.current.isOpen("notifications")) winsRef.current.focusWindow("notifications");
      else setOpenDrawer("notifications");
      fetchNotifications();
    };
    const onMessage = (event: MessageEvent) => {
      const data = event.data as { type?: string; url?: string } | null;
      if (data?.type === "open-url" && data.url) {
        window.location.hash = data.url.replace(/^\/?#/, "#");
        openInbox();
      }
    };
    openInbox();
    window.addEventListener("hashchange", openInbox);
    navigator.serviceWorker?.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("hashchange", openInbox);
      navigator.serviceWorker?.removeEventListener("message", onMessage);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSaveSettings = async (patch: Partial<RuntimeSettingsResponse>) => {
    const res = await fetch("/api/settings", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    if (res.ok) {
      const updated: RuntimeSettingsResponse = await res.json();
      setRuntimeSettings(updated);
      setMaxHistoryContext(updated.max_history_messages);
      fetchChatHistory();
    }
  };

  /** Cambio rápido de diseño/tema (paleta, selector de la cabecera): se ve al instante y se guarda en el servidor. */
  const handleSetAppearance = useCallback(async (nextDesign: DesignId, nextTheme: ThemeId) => {
    applyAppearance(nextDesign, nextTheme);
    try {
      const res = await fetch("/api/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ design: nextDesign, theme: nextTheme }),
      });
      if (res.ok) setRuntimeSettings((await res.json()) as RuntimeSettingsResponse);
    } catch {
      // sin conexión: el cambio se queda solo en este navegador (caché local)
    }
  }, []);

  // ⌘K / Ctrl+K: paleta de comandos (en Notas, ⌘K sigue siendo el conmutador de notas de esa página).
  const pageRef = useRef(page);
  pageRef.current = page;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== "k") return;
      if (pageRef.current === "notes") return;
      e.preventDefault();
      setPaletteOpen((v) => !v);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const handleClearHistory = useCallback(async () => {
    const sid = activeSessionRef.current;
    await fetch(`/api/chat/history?session_id=${encodeURIComponent(sid)}`, { method: "DELETE" });
    setMessages([]);
    setPendingConfs([]);
    fetchConversations();
    if (panelOpen("backend")) fetchBackend();
  }, [fetchBackend, fetchConversations, panelOpen]);

  const handleCreateConversation = useCallback(async () => {
    const res = await fetch("/api/conversations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: "Nueva conversación" }),
    });
    if (res.ok) {
      const data = await res.json();
      const created: ChatConversationItem | undefined = data.conversation;
      if (created?.session_id) {
        setActiveSessionId(created.session_id);
        setMessages([]);
        setPendingConfs([]);
        if (window.innerWidth < 1024) setHistoryOpen(false);
        fetchConversations();
      }
    }
  }, [fetchConversations]);

  const handleSelectConversation = useCallback((sid: string) => {
    setActiveSessionId(sid);
    setPendingConfs([]);
    if (window.innerWidth < 1024) setHistoryOpen(false);
  }, []);

  // Search result → open that conversation and scroll to the message (loading more history if needed).
  const handleOpenSearchResult = useCallback(
    (sid: string, messageId: number) => {
      scrollTargetRef.current = { sid, id: String(messageId), expanded: false };
      if (window.innerWidth < 1024) setHistoryOpen(false);
      if (sid === activeSessionRef.current) {
        fetchChatHistory(sid, 400);
        scrollTargetRef.current.expanded = true;
      } else {
        setPendingConfs([]);
        setActiveSessionId(sid);
      }
    },
    [fetchChatHistory],
  );

  useEffect(() => {
    const target = scrollTargetRef.current;
    if (!target || target.sid !== activeSessionId || messages.length === 0) return;
    const el = chatScrollRef.current?.querySelector<HTMLElement>(`[data-message-id="${CSS.escape(target.id)}"]`);
    if (el) {
      scrollTargetRef.current = null;
      window.requestAnimationFrame(() => {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        el.classList.add("ring-2", "ring-amber-400/60");
        window.setTimeout(() => el.classList.remove("ring-2", "ring-amber-400/60"), 2200);
      });
    } else if (!target.expanded) {
      target.expanded = true;
      fetchChatHistory(target.sid, 400);
    } else {
      scrollTargetRef.current = null;
    }
  }, [messages, activeSessionId, fetchChatHistory]);

  const handleRenameConversation = useCallback(
    async (sid: string, nextTitle: string) => {
      const clean = nextTitle.trim();
      if (!clean) return;
      const res = await fetch(`/api/conversations/${encodeURIComponent(sid)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: clean }),
      });
      if (res.ok) {
        fetchConversations();
      }
    },
    [fetchConversations],
  );

  const handleDeleteConversation = useCallback(
    async (sid: string) => {
      await fetch(`/api/conversations/${encodeURIComponent(sid)}`, { method: "DELETE" });
      if (sid === activeSessionRef.current) {
        setActiveSessionId(DEFAULT_WEB_SESSION_ID);
        fetchChatHistory(DEFAULT_WEB_SESSION_ID);
      }
      fetchConversations();
    },
    [fetchChatHistory, fetchConversations],
  );

  const handleResolveConfirmation = async (id: number, approve: boolean, allowOverlap = false) => {
    setAvatarState("thinking");
    setActiveAgents(["orchestrator"]);
    setActiveToolLabel("Ian procesando confirmación…");
    try {
      const res = await fetch(`/api/confirmations/${id}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: activeSessionRef.current, approve, allow_overlap: allowOverlap }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(String(data?.detail || `No se pudo resolver la confirmación (HTTP ${res.status}).`));
      }
      setPendingConfs(data.pending_confirmations || []);
      await fetchChatHistory();
      const confAgents: string[] = Array.isArray(data.agents_used) && data.agents_used.length ? data.agents_used : ["orchestrator"];
      playReplyVoice(String(data.reply || ""), null, null, confAgents);
      if (panelOpen("calendar")) fetchCalendar();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Error resolviendo confirmación");
      setAvatarState("error");
    }
  };

  const refreshOpenDrawer = useCallback(() => {
    fetchNotifications();
    if (panelOpen("calendar")) fetchCalendar();
    if (panelOpen("finances")) fetchFinances();
    if (panelOpen("backend")) fetchBackend();
  }, [fetchBackend, fetchCalendar, fetchFinances, fetchNotifications, panelOpen]);

  const { streamingContent, streamingAgent, streamingArtifacts, sendStreamingMessage } = useChatStream({
    activeSessionRef,
    avatarState,
    setAvatarState,
    setActiveAgents,
    setActiveToolLabel,
    setProcessSteps,
    setSseSubagents,
    setMessages,
    setPendingConfs,
    setErrorMsg,
    setLastFailedText,
    stopAudioPlayback,
    playReplyVoice,
    fetchLiveAgents,
    fetchConversations,
    refreshOpenDrawer,
  });

  const sendUploadedMedia = useCallback(
    async (file: File, caption: string) => {
      if (avatarStateRef.current === "thinking" || avatarStateRef.current === "working") return;
      setErrorMsg(null);
      setActiveToolLabel(`Procesando adjunto: ${file.name}…`);
      setAvatarState("thinking");
      setActiveAgents(["orchestrator"]);

      try {
        const form = new FormData();
        form.append("file", file, file.name);
        form.append("caption", caption);
        form.append("session_id", activeSessionRef.current);

        const res = await fetch("/api/chat/upload", { method: "POST", body: form });
        if (!res.ok) {
          const errPayload = await res.json().catch(() => ({}));
          throw new Error(String(errPayload.detail || "Error subiendo adjunto multimedia."));
        }
        const data = await res.json();
        setActiveToolLabel(null);
        setPendingConfs(data.pending_confirmations || []);

        const artifacts: VisualArtifactItem[] = Array.isArray(data.visual_artifacts) ? data.visual_artifacts : [];
        const usedAgents: string[] = Array.isArray(data.agents_used) ? data.agents_used : [];
        const primaryAgent = data.primary_agent || "orchestrator";
        const userSummary = caption.trim()
          ? `📎 ${file.name}\n${caption.trim()}`
          : `📎 Adjunto enviado: ${file.name}`;

        setMessages((prev) => [
          ...prev,
          {
            id: `tmp-mu-${Date.now()}`,
            role: "user" as const,
            content: userSummary,
            created_at: new Date().toISOString(),
            in_active_context: true,
          },
          {
            id: `tmp-ma-${Date.now() + 1}`,
            role: "assistant" as const,
            content: data.reply,
            created_at: new Date().toISOString(),
            in_active_context: true,
            agent_id: primaryAgent,
            agents_used: usedAgents,
            visual_artifacts: artifacts,
            audio_b64: data.audio_b64,
            audio_mime: data.audio_mime,
          },
        ]);

        playReplyVoice(data.reply, data.audio_b64, data.audio_mime, usedAgents);
        fetchConversations();
        refreshOpenDrawer();
      } catch (err) {
        setActiveToolLabel(null);
        setActiveAgents([]);
        setErrorMsg(err instanceof Error ? err.message : "Error subiendo adjunto");
        setAvatarState("error");
      }
    },
    [fetchConversations, playReplyVoice, refreshOpenDrawer],
  );

  const sendTextMessage = async (overrideText?: string) => {
    const text = (overrideText ?? inputText).trim();
    if (avatarState === "thinking" || avatarState === "working") return;
    if (pendingMediaFile && !overrideText) {
      const file = pendingMediaFile;
      setPendingMediaFile(null);
      setInputText("");
      await sendUploadedMedia(file, text);
      return;
    }
    if (!text) return;
    if (!overrideText) {
      const cmd = parseCommand(text);
      if (cmd) {
        setInputText("");
        runChatCommand(cmd.id, cmd.rest);
        return;
      }
      setInputText("");
    }
    await sendStreamingMessage(text);
  };

  const showChatNotice = (text: string) => {
    setChatNotice(text);
    window.setTimeout(() => setChatNotice((cur) => (cur === text ? null : cur)), 6000);
  };

  // Slash commands from the composer (/briefing, /gasto, /pendientes, /nueva, /buscar, /limpiar).
  const runChatCommand = async (id: ChatCommandId, rest: string) => {
    if (id === "nueva") {
      await handleCreateConversation();
    } else if (id === "limpiar") {
      if (window.confirm("¿Vaciar esta conversación? No se puede deshacer.")) await handleClearHistory();
    } else if (id === "buscar") {
      setHistoryOpen(true);
      setSearchFocusToken((n) => n + 1);
    } else if (id === "gasto") {
      if (rest) await sendStreamingMessage(`Apunta un gasto: ${rest}`);
      else setInputText("Apunta un gasto: ");
    } else if (id === "pendientes") {
      await sendStreamingMessage(
        "¿Qué tengo pendiente? Recordatorios, tareas, eventos que quedan hoy y confirmaciones abiertas.",
      );
    } else if (id === "briefing") {
      try {
        const res = await fetch("/api/schedules");
        const data = res.ok ? await res.json() : { schedules: [] };
        const list: Array<{ id: string; name: string; prompt?: string }> = Array.isArray(data.schedules) ? data.schedules : [];
        const briefing = list.find((sc) => /briefing/i.test(sc.name)) || list.find((sc) => /briefing/i.test(sc.prompt || ""));
        if (!briefing) {
          await sendStreamingMessage("Hazme el briefing de hoy: agenda, tiempo, recuperación y correos importantes.");
          return;
        }
        const run = await fetch(`/api/schedules/${encodeURIComponent(briefing.id)}/run`, { method: "POST" });
        const out = await run.json().catch(() => ({}));
        if (!run.ok) throw new Error(String(out?.detail || `HTTP ${run.status}`));
        showChatNotice(`«${briefing.name}» en marcha: te llegará a Avisos (y Telegram) en unos segundos.`);
        window.setTimeout(fetchNotifications, 15000);
        window.setTimeout(fetchNotifications, 45000);
      } catch (err) {
        setErrorMsg(`No pude lanzar el briefing: ${err instanceof Error ? err.message : String(err)}`);
      }
    }
  };

  const composerAssist = useComposerAssist({
    text: inputText,
    setText: setInputText,
    onCommand: (id, rest) => {
      void runChatCommand(id, rest);
    },
  });

  const handleSuggestion = (prompt: string) => {
    if (prompt.endsWith(": ")) setInputText(prompt);
    else void sendTextMessage(prompt);
  };

  const handleOpenNote = useCallback(
    (path: string) => {
      selectNote(path);
    },
    [selectNote],
  );

  const handleOpenCalendar = useCallback(() => {
    setMenuOpen(false);
    if (winsRef.current.isOpen("calendar")) winsRef.current.focusWindow("calendar");
    else setOpenDrawer("calendar");
    fetchCalendar();
  }, [fetchCalendar]);

  // Send captured audio turn to /api/chat/audio
  const submitAudioBlob = useCallback(
    async (blob: Blob) => {
      if (blob.size < 1000 || callBusySendingRef.current) {
        if (callActiveRef.current) setAvatarState("listening");
        return;
      }
      callBusySendingRef.current = true;
      setErrorMsg(null);
      setCallHint(null);
      setActiveToolLabel("Transcribiendo audio y consultando a Ian…");
      setAvatarState("thinking");
      setActiveAgents(["orchestrator"]);

      try {
        const ext = blob.type.includes("wav") ? "wav" : blob.type.includes("mp4") ? "m4a" : "webm";
        const form = new FormData();
        form.append("audio", blob, `call_turn.${ext}`);
        form.append("session_id", activeSessionRef.current);

        const res = await fetch("/api/chat/audio", { method: "POST", body: form });
        if (!res.ok) throw new Error("Error procesando el turno de audio.");
        const data = await res.json();

        setActiveToolLabel(null);
        if (data.stt_status === "stt_error" || data.stt_status === "error") {
          setCallHint(String(data.reply || "No he podido procesar tu nota de voz. Inténtalo otra vez."));
          setAvatarState(callActiveRef.current ? "listening" : "idle");
          setActiveAgents([]);
          return;
        }
        if (data.stt_status === "no_speech" || !data.transcript) {
          setCallHint("No se detectó voz clara — habla un poco más cerca");
          if (callActiveRef.current) {
            setAvatarState("listening");
            setActiveAgents([]);
          } else {
            setAvatarState("idle");
            setActiveAgents([]);
          }
          return;
        }

        setPendingConfs(data.pending_confirmations || []);
        const artifacts: VisualArtifactItem[] = Array.isArray(data.visual_artifacts) ? data.visual_artifacts : [];
        const usedAgents: string[] = Array.isArray(data.agents_used) ? data.agents_used : [];
        const primaryAgent = data.primary_agent || "orchestrator";

        setMessages((prev) => [
          ...prev,
          {
            id: `tmp-vu-${Date.now()}`,
            role: "user" as const,
            content: data.transcript,
            created_at: new Date().toISOString(),
            in_active_context: true,
            is_voice: true,
          },
          {
            id: `tmp-va-${Date.now() + 1}`,
            role: "assistant" as const,
            content: data.reply,
            created_at: new Date().toISOString(),
            in_active_context: true,
            agent_id: primaryAgent,
            agents_used: usedAgents,
            visual_artifacts: artifacts,
            audio_b64: data.audio_b64,
            audio_mime: data.audio_mime,
            is_voice: true,
          },
        ]);

        playReplyVoice(data.reply, data.audio_b64, data.audio_mime, usedAgents);
        refreshOpenDrawer();
      } catch (err) {
        setActiveToolLabel(null);
        setActiveAgents([]);
        setErrorMsg(err instanceof Error ? err.message : "Error de audio");
        setAvatarState("error");
      } finally {
        callBusySendingRef.current = false;
      }
    },
    [playReplyVoice, refreshOpenDrawer],
  );

  const hangUpCall = useCallback(() => {
    callActiveRef.current = false;
    setCallActive(false);
    setCallSpeakingDetected(false);
    setCallSpeechSec(0);
    setCallMicLabel("");
    setCallHint(null);
    voiceEnergyRef.current = 0;
    if (auraRef.current) auraRef.current.style.transform = "";
    for (const bar of voiceBarRefs.current) {
      if (bar) bar.style.transform = "scaleY(0.22)";
    }
    if (liveCallRef.current) {
      liveCallRef.current.stop();
      liveCallRef.current = null;
    }
    stopAudioPlayback(false);
    setAvatarState("idle");
    setActiveAgents([]);
  }, [stopAudioPlayback]);

  // Pause VAD capture automatically while thinking or speaking so the agent never triggers itself
  useEffect(() => {
    if (!callActive || !liveCallRef.current) return;
    liveCallRef.current.setPaused(
      callBusySendingRef.current ||
        avatarState === "thinking" ||
        avatarState === "working" ||
        avatarState === "speaking",
    );
  }, [avatarState, callActive]);

  const startLiveCall = async () => {
    if (callActive) {
      hangUpCall();
      return;
    }
    // Ignore repeated clicks while the mic permission prompt is open.
    if (callStartingRef.current) return;
    callStartingRef.current = true;
    stopAudioPlayback(false);
    setErrorMsg(null);
    setCallHint(null);

    const VOICE_BINS = [1, 2, 3, 5, 7, 9, 12, 16, 20, 26, 32];
    const controller = new LiveCallController({
      onMicReady: (label) => {
        setCallMicLabel(label);
      },
      onSpeechState: (speaking, elapsedSec) => {
        setCallSpeakingDetected(speaking);
        setCallSpeechSec(elapsedSec);
        if (speaking) setCallHint(null);
      },
      onMeter: (level, thresholdLevel, freqData) => {
        voiceEnergyRef.current = level;
        for (let b = 0; b < VOICE_BINS.length; b++) {
          const bar = voiceBarRefs.current[b];
          if (!bar) continue;
          const mag = (freqData[VOICE_BINS[b]] || 0) / 255;
          const ratio = Math.max(0.2, Math.min(1, mag * 1.4 + level * 0.3));
          bar.style.transform = `scaleY(${ratio.toFixed(3)})`;
          bar.style.opacity = level >= thresholdLevel ? "1" : "0.55";
        }
        if (auraRef.current && avatarStateRef.current === "listening") {
          auraRef.current.style.transform = `scale(${(1 + Math.min(0.16, level * 0.25)).toFixed(3)})`;
        }
      },
      onTurnCaptured: (wavBlob) => {
        submitAudioBlob(wavBlob);
      },
      onError: (msg) => {
        setErrorMsg(msg);
        setAvatarState("error");
      },
    });

    try {
      callActiveRef.current = true;
      liveCallRef.current = controller;
      await controller.start();
      setCallActive(true);
      setAvatarState("listening");
    } catch {
      controller.stop();
      callActiveRef.current = false;
      liveCallRef.current = null;
      setErrorMsg("No se pudo acceder al micrófono. Revisa los permisos del navegador.");
      setAvatarState("error");
    } finally {
      callStartingRef.current = false;
    }
  };

  const flushCallSegmentNow = () => {
    liveCallRef.current?.flushNow();
  };

  const discardCallSegment = () => {
    liveCallRef.current?.discardCurrent();
  };

  useEffect(() => {
    return () => {
      hangUpCall();
      calendarAbortRef.current?.abort();
      financesAbortRef.current?.abort();
    };
  }, [hangUpCall]);

  const handleMenuKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') || []);
    if (items.length === 0) return;
    const currentIdx = items.indexOf(document.activeElement as HTMLButtonElement);

    if (e.key === "ArrowDown") {
      e.preventDefault();
      items[(currentIdx + 1) % items.length].focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      items[(currentIdx - 1 + items.length) % items.length].focus();
    } else if (e.key === "Home") {
      e.preventDefault();
      items[0].focus();
    } else if (e.key === "End") {
      e.preventDefault();
      items[items.length - 1].focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      setMenuOpen(false);
      menuTriggerRef.current?.focus();
    }
  };

  const handlePlayMessageVoice = useCallback(
    (text: string, audioB64: string, audioMime: string, agentsUsed: string[]) => {
      playReplyVoice(text, audioB64, audioMime, agentsUsed);
    },
    [playReplyVoice],
  );

  const voicePolicy = runtimeSettings?.voice_reply_policy || "match_input";
  const stageCovered = openDrawer !== null || inspectorOpen || Boolean(fullscreenVisual) || page !== "chat";
  // Modo libre: los especialistas activos salen del escenario a los márgenes del chat
  // (solo si caben; en móvil o con el escenario muy ancho se quedan en su sitio).
  const swarmEnabled = agentLife.effective === "free" && !stageCovered;
  const detachedRoles =
    swarmEnabled && swarmLanesOk
      ? Array.from(
          new Set([
            ...(avatarState === "thinking" || avatarState === "working"
              ? activeAgents.filter((a) => a !== "orchestrator")
              : []),
            ...swarmRoles,
          ]),
        )
      : [];
  const activeLeadId = activeAgents[activeAgents.length - 1] || "orchestrator";
  const activeLead = ROLE_PROFILES[activeLeadId as keyof typeof ROLE_PROFILES] || ROLE_PROFILES.orchestrator;

  const conversationMenu = (
  <ConversationMenu
    title={
      conversations.find((c) => c.session_id === activeSessionId)?.title ||
      (activeSessionId === DEFAULT_WEB_SESSION_ID ? "Principal" : "Conversación")
    }
    contextInfo={messages.length > 0 ? `Ian tiene en cuenta los últimos ${maxHistoryContext}` : undefined}
    canClear={messages.length > 0}
    onNew={handleCreateConversation}
    onRename={(t) => handleRenameConversation(activeSessionId, t)}
    onClear={handleClearHistory}
    onOpenHistory={() => setHistoryOpen(true)}
  />
  );

  const unreadCount = notificationsData?.unread_count || 0;
  const handleNavigate = (entry: NavEntry) => {
    if (entry.target.kind === "page") {
      setMenuOpen(false);
      setOpenDrawer(null);
      if ((entry.target.page === "notes" || entry.target.page === "system") && wins.isOpen(entry.target.page)) {
        wins.focusWindow(entry.target.page);
        return;
      }
      setPage(entry.target.page);
    } else {
      toggleDrawer(entry.target.drawer);
    }
  };
  const openCallScreen = () => {
    stopAudioPlayback(false);
    setLivePanelOpen(true);
  };
  const openSearchHistory = () => {
    setHistoryOpen(true);
    setSearchFocusToken((n) => n + 1);
  };

  const bellButton = design !== "teatro" ? (
    <BellButton unread={unreadCount} active={openDrawer === "notifications"} onClick={() => toggleDrawer("notifications")} />
  ) : (
    <button
      type="button"
      onClick={() => toggleDrawer("notifications")}
      aria-label="Abrir buzón de avisos y recordatorios"
      className={`relative pressable glass-pill min-w-[42px] min-h-[42px] rounded-full flex items-center justify-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
        openDrawer === "notifications"
          ? "border-amber-400/50 text-ink-amber bg-fg/10"
          : "text-fg-2 hover:text-fg hover:border-fg/25"
      }`}
    >
      <Bell className="w-4 h-4" aria-hidden="true" />
      {unreadCount > 0 && (
        <span className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-amber-400 text-slate-950 text-[10px] font-semibold flex items-center justify-center leading-none shadow">
          {unreadCount > 9 ? "9+" : unreadCount}
        </span>
      )}
    </button>
  );

  const searchButtonMobile = design !== "teatro" && (
    <button
      type="button"
      onClick={() => setPaletteOpen(true)}
      aria-label="Buscar o pedir algo"
      className="nav-bell pressable"
    >
      <Search className="w-[18px] h-[18px]" aria-hidden="true" />
    </button>
  );

  const historySidebar = (
    <ConversationSidebar
      open={historyOpen}
      onClose={() => setHistoryOpen(false)}
      conversations={conversations}
      activeSessionId={activeSessionId}
      onSelect={(sid) => {
        handleSelectConversation(sid);
        setHistoryOpen(false);
      }}
      overlay
      onCreate={() => {
        handleCreateConversation();
        setHistoryOpen(false);
      }}
      onRename={handleRenameConversation}
      onDelete={handleDeleteConversation}
      onOpenResult={(sid, messageId) => {
        handleOpenSearchResult(sid, messageId);
        setHistoryOpen(false);
      }}
      searchFocusToken={searchFocusToken}
    />
  );

  // ── Ventanas flotantes (escritorio ≥ 1024 px) ────────────────────────────────────────────────
  // Los contenidos de cada cajón son paneles reutilizables; el cajón y la ventana comparten exactamente las mismas props.
  // `WindowLayer` se pinta dentro de App: cada render de la app vuelve a llamar a `renderWindow`, así que no hay closures obsoletas.
  const calendarPanelProps = {
    loading: calendarLoading,
    data: calendarData,
    viewMode: calendarView,
    anchorDate: calendarAnchor,
    onChangeView: (v: CalendarViewMode, nextDate?: Date) => {
      const targetDate = nextDate || calendarAnchor;
      setCalendarView(v);
      setCalendarAnchor(targetDate);
      fetchCalendar(v, targetDate);
    },
    onResolveConfirmation: handleResolveConfirmation,
    onQuickCreateEvent: async (payload: { title: string; start_iso: string; end_iso: string; description: string; calendar_id: string }) => {
      const res = await fetch("/api/calendar/events", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...payload, session_id: activeSessionRef.current }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data?.status !== "created") {
        const conflicts = Array.isArray(data?.conflicts)
          ? data.conflicts.map((c: { title?: string }) => c.title || "?").join(", ")
          : "";
        throw new Error(
          data?.status === "conflict_detected"
            ? `Se solapa con: ${conflicts || "otro evento"}. Cambia la hora o pídeselo a Ian.`
            : String(data?.message || data?.detail || "No se pudo crear el evento."),
        );
      }
      await fetchCalendar(calendarView, calendarAnchor);
    },
    onAskClaudiaDelete: (ev: CalendarEventItem) => {
      if (openDrawerRef.current === "calendar") setOpenDrawer(null);
      sendTextMessage(`Elimina el evento "${ev.title}" del ${ev.start.slice(0, 10)}`);
    },
  };

  const financesPanelProps = {
    loading: financesLoading,
    data: financesData,
    selectedMonth,
    onChangeMonth: (m: string) => {
      setSelectedMonth(m);
      fetchFinances(m);
    },
  };

  const backendPanelProps = {
    loading: backendLoading,
    data: backendData,
    onRefresh: fetchBackend,
    onClearHistory: handleClearHistory,
    onLearnFromChat: async () => {
      await fetch("/api/memory/learn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: activeSessionRef.current, limit: 12 }),
      });
      await fetchBackend();
    },
    onAddPreference: async (payload: { scope: string; pref_key: string; rule_text: string }) => {
      const res = await fetch("/api/memory/preferences", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || "No se pudo guardar la preferencia.");
      }
      await fetchBackend();
    },
    onSupersedePreference: async (id: number) => {
      await fetch(`/api/memory/preferences/${id}`, { method: "DELETE" });
      await fetchBackend();
    },
    onAddFact: async (payload: { category: string; fact_key: string; summary: string }) => {
      const res = await fetch("/api/memory/facts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || "No se pudo guardar el hecho.");
      }
      await fetchBackend();
    },
    onInvalidateFact: async (id: number) => {
      await fetch(`/api/memory/facts/${id}`, { method: "DELETE" });
      await fetchBackend();
    },
  };

  const notificationsPanelProps = {
    loading: notificationsLoading,
    data: notificationsData,
    onRefresh: fetchNotifications,
    onMarkRead: async (id: number) => {
      await fetch(`/api/notifications/${id}/read`, { method: "POST" });
      fetchNotifications();
    },
    onMarkAllRead: async () => {
      await fetch("/api/notifications/read-all", { method: "POST" });
      fetchNotifications();
    },
    onMuteSender: async (id: number) => {
      await fetch(`/api/notifications/${id}/mute-sender`, { method: "POST" });
      fetchNotifications();
    },
    onCompleteReminder: async (id: number) => {
      await fetch(`/api/reminders/${id}/complete`, { method: "POST" });
      fetchNotifications();
    },
    onOpenNote: (path: string) => {
      selectNote(path);
    },
  };

  const cancelAgentJob = async (jobId: string) => {
    await fetch(`/api/agents/live/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
    fetchLiveAgents();
  };

  /** Contenido de una ventana (se vuelve a llamar en cada render: datos y closures al día). */
  const renderWindow = (id: PopOutId, arg?: string): React.ReactNode => {
    switch (id) {
      case "calendar":
        return <CalendarPanel {...calendarPanelProps} />;
      case "finances":
        return <FinancesPanel {...financesPanelProps} />;
      case "notes":
        return <NotesPage windowed initialPath={notesInitialPathRef.current} />;
      case "notifications":
        return <NotificationsPanel {...notificationsPanelProps} />;
      case "schedules":
        return <SchedulesPanel />;
      case "workshop":
        return <WorkshopPanel />;
      case "backend":
        return <BackendPanel {...backendPanelProps} />;
      case "settings":
        return <SettingsPanel settings={runtimeSettings} onSave={handleSaveSettings} onRefreshQuotas={() => fetchSettings(true)} />;
      case "system":
        return <SystemPage />;
      case "agent":
        return (
          <AgentDetailWindow
            agentId={arg || "orchestrator"}
            liveJobs={liveJobsSnap}
            activeAgents={activeAgents}
            runtimeSettings={runtimeSettings}
            onUpdateControl={updateAgentControl}
            onCancelJob={cancelAgentJob}
          />
        );
    }
  };

  const windowActions = (id: PopOutId): React.ReactNode => {
    if (id === "calendar")
      return (
        <IconButton label="Actualizar" size="sm" onClick={() => fetchCalendar(calendarView, calendarAnchor)}>
          <RefreshCw className={`w-4 h-4 ${calendarLoading ? "animate-spin" : ""}`} aria-hidden="true" />
        </IconButton>
      );
    if (id === "finances")
      return (
        <IconButton label="Actualizar" size="sm" onClick={() => fetchFinances(selectedMonth)}>
          <RefreshCw className={`w-4 h-4 ${financesLoading ? "animate-spin" : ""}`} aria-hidden="true" />
        </IconButton>
      );
    return null;
  };

  renderWindowRef.current = renderWindow;
  windowActionsRef.current = windowActions;

  /** Saca un panel a una ventana: cierra su cajón (o deja la página) y carga sus datos. */
  popOutImplRef.current = (id: PopOutId, arg?: string) => {
    const w = winsRef.current;
    if (!w.enabled) return;
    const winId = id === "agent" ? `agent:${arg || "orchestrator"}` : id;
    const nav = id === "agent" ? null : NAV[id];
    const profile = id === "agent" ? agentProfile(arg) : null;
    const spec: WindowSpec = {
      id: winId,
      title: profile ? `Agente · ${profile.name}` : nav ? (nav.labels?.[design] ?? nav.label) : id,
      icon: nav?.icon ?? Bot,
      render: () => renderWindowRef.current(id, arg),
      actions: () => windowActionsRef.current(id),
      defaultRect: WINDOW_SIZES[id],
    };
    if (id === "notes") notesInitialPathRef.current = page === "notes" ? currentNotePath() : null;
    if (!w.openWindow(spec)) return;
    setMenuOpen(false);
    if (openDrawerRef.current === id) setOpenDrawer(null);
    if ((id === "notes" || id === "system") && page === id) setPage("chat");
    if (id === "agent" && /^#\/agen(tes|ts)\//i.test(window.location.hash)) window.location.hash = "#/agentes";
    if (id === "calendar") fetchCalendar(calendarView, calendarAnchor);
    if (id === "finances") fetchFinances(selectedMonth);
    if (id === "backend") fetchBackend();
    if (id === "settings") fetchSettings();
    if (id === "notifications") fetchNotifications();
  };

  if (livePanelOpen) {
    const leaveCall = () => {
      setLivePanelOpen(false);
      const sid = activeSessionRef.current;
      void fetchChatHistory(sid);
      void fetch(`/api/confirmations?session_id=${encodeURIComponent(sid)}`)
        .then((response) => response.ok ? response.json() : null)
        .then((data) => {
          if (activeSessionRef.current === sid && Array.isArray(data?.pending)) setPendingConfs(data.pending);
        })
        .catch(() => undefined);
    };
    return <LiveCallScreen sessionId={activeSessionRef.current} onHangup={leaveCall}
      onSendNote={(audio) => { setLivePanelOpen(false); void submitAudioBlob(audio); }}
      onFallback={() => { leaveCall(); void startLiveCall(); }} />;
  }

  const SkinPageIcon = navIcon(NAV[page], design);

  return (
    <PopoutProvider value={popOut}>
    <div className="app-root relative h-dvh w-screen overflow-hidden flex flex-col">
      {/* Warm atmospheric spotlight layer */}
      <div aria-hidden="true" className="stage-spotlight pointer-events-none fixed inset-0 z-0" />
      {skin && <SkinBackdrop skin={skin} theme={themeId} onStage={page === "chat"} busy={isBusyState} calm={agentLife.effective === "off"} />}

      {/* Top bar: subtle live identity + notifications bell + views dropdown */}
      {/* Phone header: one row under the notch (safe-area) */}
      <header className="mhead md:hidden relative z-20 shrink-0 flex items-center gap-2 px-3 pb-2 pt-[max(0.625rem,var(--sat))] border-b border-fg/8">
        {page === "chat" ? (
          <>
            <button
              type="button"
              onClick={() => setHistoryOpen(true)}
              aria-label="Mostrar historial de conversaciones"
              className="pressable glass-pill w-10 h-10 shrink-0 rounded-full flex items-center justify-center text-fg-2"
            >
              <PanelLeft className="w-4 h-4" aria-hidden="true" />
            </button>
            <div className="flex-1 min-w-0 text-[13px]">{conversationMenu}</div>
          </>
        ) : (
          <h1 className="flex-1 min-w-0 pl-1 font-display text-xl text-fg">
            {page === "agents" ? "Agentes" : page === "notes" ? "Notas" : page === "system" ? "Sistema" : design === "teatro" ? "Vida" : "Hoy"}
          </h1>
        )}
        {searchButtonMobile}
        {bellButton}
      </header>

      {design !== "teatro" && (
        <DesktopNav
          design={design}
          designId={designId}
          theme={themeId}
          page={page}
          openDrawer={openDrawer}
          unread={unreadCount}
          leadRole={(activeLeadId in ROLE_PROFILES ? activeLeadId : "orchestrator") as AvatarRole}
          avatarState={avatarState}
          onNavigate={handleNavigate}
          onSearch={() => setPaletteOpen(true)}
          onSetTheme={(t) => void handleSetAppearance(designId, t)}
          onPopOut={wins.enabled ? popOut : undefined}
        />
      )}

      {design === "teatro" && (
      <header className="hidden md:flex relative z-20 shrink-0 items-center justify-between px-3.5 sm:px-6 py-2.5 sm:py-3 pt-[max(0.625rem,var(--sat))] border-b border-fg/8">
        <div className="flex items-center gap-2.5 text-xs tracking-[0.18em] uppercase text-fg-2">
          <span
            aria-hidden="true"
            className="w-2 h-2 rounded-full transition-colors duration-300"
            style={{ backgroundColor: activeLead.color, boxShadow: `0 0 12px ${activeLead.color}` }}
          />
          <span translate="no" className="text-fg font-medium">
            {activeLead.name}
          </span>
          {["working", "thinking", "speaking", "error"].includes(avatarState) && (
            <span className="hidden sm:inline text-[11px] tracking-normal normal-case text-fg-3">
              · {avatarState === "working" ? "Trabajando" : avatarState === "thinking" ? "Pensando" : avatarState === "speaking" ? "Hablando" : "Algo ha fallado"}
            </span>
          )}
        </div>

        <nav aria-label="Páginas" className="glass-pill rounded-full p-1 flex items-center gap-0.5">
          {PAGE_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = page === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setPage(tab.id)}
                aria-current={active ? "page" : undefined}
                aria-label={tab.label}
                className={`pressable rounded-full min-h-[34px] px-2.5 sm:px-3.5 text-xs font-medium inline-flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                  active ? "bg-amber-500/20 text-ink-amber border border-amber-400/40" : "text-fg-2 hover:text-fg border border-transparent"
                }`}
              >
                <Icon className="w-3.5 h-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">{tab.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          <BrowserStatusPill />
          {bellButton}

          <div className="relative" ref={menuRef}>
            <button
              ref={menuTriggerRef}
              type="button"
              onClick={() => setMenuOpen((prev) => !prev)}
              aria-expanded={menuOpen}
              aria-haspopup="menu"
              aria-label="Abrir menú de vistas"
              className={`pressable glass-pill min-h-[42px] px-3 py-2 rounded-full flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                menuOpen || openDrawer
                  ? "border-amber-400/50 text-ink-amber bg-fg/10"
                  : "text-fg-2 hover:text-fg hover:border-fg/25"
              }`}
            >
              <LayoutGrid className="w-4 h-4" aria-hidden="true" />
              <ChevronDown
                aria-hidden="true"
                className={`w-3.5 h-3.5 transition-transform duration-150 ${menuOpen ? "rotate-180" : ""}`}
              />
            </button>

            {menuPresence.mounted && (
              <div
                role="menu"
                data-state={menuPresence.state}
                onKeyDown={handleMenuKeyDown}
                className="dropdown-panel absolute right-0 mt-2 w-60 max-h-[75vh] overflow-y-auto glass-dropdown rounded-2xl p-1.5 shadow-2xl flex flex-col gap-0.5 z-30"
              >
                {DRAWER_MENU_GROUPS.map((group, gIdx) => (
                  <div key={group.id} role="group" aria-label={group.label} className={gIdx > 0 ? "mt-1 pt-1 border-t border-fg/8" : ""}>
                    <p className="px-3.5 pt-1.5 pb-1 text-[10px] uppercase tracking-[0.16em] text-fg-3">{group.label}</p>
                {group.items.map((item) => {
                  const isActive = openDrawer === item.id;
                  const Icon = item.icon;
                  return (
                    <div key={item.id} className="flex items-center gap-0.5">
                    <button
                      role="menuitem"
                      type="button"
                      onClick={() => toggleDrawer(item.id)}
                      className={`pressable flex-1 min-w-0 text-left px-3 py-2.5 rounded-xl text-[13px] font-medium flex items-center gap-2.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
                        isActive ? "bg-accent/14 text-fg" : "text-fg-2 hover:bg-fg/[0.06] hover:text-fg"
                      }`}
                    >
                      <Icon className={`w-4 h-4 shrink-0 ${isActive ? "text-accent" : "text-fg-3"}`} aria-hidden="true" />
                      <span>{item.label}</span>
                    </button>
                    {wins.enabled && (
                      <button
                        role="menuitem"
                        type="button"
                        onClick={() => popOut(item.id as PopOutId)}
                        aria-label={`Sacar ${item.label} a ventana`}
                        title="Sacar a ventana"
                        className="pressable shrink-0 min-w-[36px] min-h-[36px] rounded-xl flex items-center justify-center text-fg-3 hover:text-fg hover:bg-fg/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                      >
                        <AppWindow className="w-4 h-4" aria-hidden="true" />
                      </button>
                    )}
                    </div>
                  );
                })}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </header>
      )}

      {/* Main Split Workspace: Resizable Left Living Fleet Stage + Central Hero Chat Column */}
      {skin && page !== "chat" && (
        <div className="skin-titlebar skin-titlebar--page hidden md:flex">
          <SkinPageIcon className="w-4 h-4 shrink-0" aria-hidden="true" />
          <span className="skin-titlebar__text">{navLabel(NAV[page], design)}</span>
          {wins.enabled && (page === "notes" || page === "system") && (
            <button type="button" className="skin-caption" aria-label={`Sacar ${navLabel(NAV[page], design)} a ventana`} title="Sacar a ventana" onClick={() => popOut(page)}>
              <Copy className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          )}
          <button type="button" className="skin-caption skin-caption--close" aria-label="Cerrar y volver al chat" title="Cerrar" onClick={() => setPage("chat")}>
            <X className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>
      )}
      {page === "agents" && (
        <Suspense fallback={<div className="flex-1" />}>
          <AgentsPage
            liveJobs={liveJobsSnap}
            activeAgents={activeAgents}
            showSubagents={showSubagents}
            onToggleSubagents={setShowSubagents}
            onInspect={openAgentInspector}
            runtimeSettings={runtimeSettings}
            onUpdateControl={updateAgentControl}
            onCancelJob={async (jobId) => {
              await fetch(`/api/agents/live/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
              fetchLiveAgents();
            }}
          />
        </Suspense>
      )}
      {page === "notes" && (
        <Suspense fallback={<div className="flex-1" />}>
          <NotesPage />
        </Suspense>
      )}
      {page === "system" && (
        <Suspense fallback={<div className="flex-1" />}>
          <SystemPage />
        </Suspense>
      )}
      {page === "life" && (
        <Suspense fallback={<div className="flex-1" />}>
          <LifePage
            onOpenDrawer={(kind) => {
              if (openDrawer !== kind) toggleDrawer(kind);
            }}
            onOpenNote={(path) => {
              selectNote(path);
            }}
          />
        </Suspense>
      )}

      {/* The chat stays mounted on other pages so a reply in flight is never lost. */}
      <main
        ref={workspaceRef}
        aria-hidden={page !== "chat" ? true : undefined}
        className={`relative z-10 flex-1 min-h-0 flex-col md:flex-row overflow-hidden ${page === "chat" ? "flex" : "hidden"} ${
          isResizingStage ? "cursor-col-resize select-none" : ""
        }`}
      >
        {/* Left Living Fleet Stage (compact horizontal dock on mobile, drifting orbital spheres on desktop) */}
        <aside
          aria-label="Flota de agentes"
          style={{ "--stage-width": `${stageWidthPct}%` } as React.CSSProperties}
          className="stage-aside w-full md:w-[var(--stage-width)] md:min-w-[230px] md:max-w-[66vw] shrink-0 p-0 md:p-2 flex flex-col items-center justify-center overflow-hidden"
        >
          {skin === "aero" && page === "chat" && <ShowRemote calm={agentLife.effective === "off"} />}
          {design !== "teatro" ? (
            <FloatingStage
              state={avatarState}
              activeAgents={activeAgents}
              activeSubagents={showSubagents ? [
                ...sseSubagents,
                ...liveJobsSnap.running
                  .filter((j) => j.is_subagent && !sseSubagents.some((s) => s.job_id === j.job_id))
                  .map((j) => ({
                    job_id: j.job_id,
                    parent_agent: j.parent_agent || j.agent_name,
                    role_name: j.role_name || "Subagente",
                  })),
              ] : []}
              activeToolLabel={activeToolLabel}
              steps={processSteps}
              errorMessage={errorMsg}
              liveJobs={liveJobsSnap}
              voiceEnergyRef={voiceEnergyRef}
              auraRef={auraRef}
              callActive={callActive}
              paused={stageCovered || page !== "chat"}
              lifeMode={agentLife.effective}
              detachedRoles={detachedRoles}
              onInspectAgent={openAgentInspector}
              onRetry={lastFailedText ? () => sendTextMessage(lastFailedText) : undefined}
              onInterruptVoice={() => stopAudioPlayback(true)}
            />
          ) : (
          <IanFace
            layoutMode="rail"
            state={avatarState}
            activeAgents={activeAgents}
            activeSubagents={showSubagents ? [
              ...sseSubagents,
              ...liveJobsSnap.running
                .filter((j) => j.is_subagent && !sseSubagents.some((s) => s.job_id === j.job_id))
                .map((j) => ({
                  job_id: j.job_id,
                  parent_agent: j.parent_agent || j.agent_name,
                  role_name: j.role_name || "Subagente",
                })),
            ] : []}
            activeToolLabel={activeToolLabel}
            steps={processSteps}
            errorMessage={errorMsg}
            voiceEnergyRef={voiceEnergyRef}
            auraRef={auraRef}
            callActive={callActive}
            paused={stageCovered || page !== "chat"}
            lifeMode={agentLife.effective}
            detachedRoles={detachedRoles}
            onInspectAgent={openAgentInspector}
            onRetry={lastFailedText ? () => sendTextMessage(lastFailedText) : undefined}
            onInterruptVoice={() => stopAudioPlayback(true)}
          />
          )}
        </aside>

        {/* Tactile Draggable Split Handle (Desktop) */}
        <div
          role="separator"
          tabIndex={0}
          aria-orientation="vertical"
          aria-label="Ajustar tamaño entre los agentes y el chat (doble clic para restablecer)"
          aria-valuemin={20}
          aria-valuemax={64}
          aria-valuenow={Math.round(stageWidthPct)}
          title="Arrastra para ajustar tamaño · Doble clic para restablecer"
          onPointerDown={(e) => {
            e.preventDefault();
            setIsResizingStage(true);
          }}
          onDoubleClick={() => setStageWidthPct(STAGE_DEFAULT_PCT[design])}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft") {
              e.preventDefault();
              setStageWidthPct((p) => Math.max(20, p - 2));
            } else if (e.key === "ArrowRight") {
              e.preventDefault();
              setStageWidthPct((p) => Math.min(64, p + 2));
            }
          }}
          className="hidden md:flex w-3 -mx-1.5 items-center justify-center cursor-col-resize z-20 shrink-0 group focus-visible:outline-none"
        >
          <span
            aria-hidden="true"
            className={`w-px h-full transition-colors duration-150 ${
              isResizingStage ? "bg-amber-400/75" : "bg-fg/10 group-hover:bg-amber-400/55"
            }`}
          />
          <span
            aria-hidden="true"
            className={`absolute w-1 h-10 rounded-full transition-colors duration-150 ${
              isResizingStage
                ? "bg-amber-400 shadow-[0_0_10px_rgba(232,155,72,0.55)]"
                : "bg-fg/20 group-hover:bg-amber-400/80"
            }`}
          />
        </div>

        {/* Central Chat Column (Gemini / ChatGPT style reading flow + Multi-Conversation Bar) */}
        <section
          ref={chatSectionRef}
          aria-label="Conversación con Ian"
          className={`chat-section flex-1 min-w-0 min-h-0 flex ${isResizingStage ? "pointer-events-none select-none" : ""}`}
        >
          <div className="chat-shell flex-1 min-w-0 min-h-0 flex flex-col">
          {skin && (
            <div className="skin-titlebar hidden md:flex">
              <Mola role="orchestrator" size={20} mini />
              <span className="skin-titlebar__text">Conversación con Ian</span>
              {skin === "aero" && isBusyState && <span className="ic-live">En directo</span>}
              <button
                type="button"
                className="skin-caption"
                aria-pressed={stageWidthPct <= 22}
                aria-label={stageWidthPct <= 22 ? "Restaurar el tamaño del chat" : "Ampliar el chat"}
                title={stageWidthPct <= 22 ? "Restaurar" : "Ampliar"}
                onClick={() => setStageWidthPct((p) => (p <= 22 ? STAGE_DEFAULT_PCT[design] : 20))}
              >
                {stageWidthPct <= 22 ? <Copy className="w-3.5 h-3.5" aria-hidden="true" /> : <Square className="w-3 h-3" aria-hidden="true" />}
              </button>
            </div>
          )}
          <div className="chat-bar max-w-3xl mx-auto w-full px-4 sm:px-8 pt-2.5 pb-1.5 hidden md:flex items-center justify-between gap-2 text-[11px] text-fg-2 border-b border-fg/5 shrink-0">
            <div className="relative flex items-center gap-1.5 min-w-0">
              <button
                type="button"
                onClick={() => setHistoryOpen((v) => !v)}
                aria-expanded={historyOpen}
                aria-label={historyOpen ? "Ocultar historial" : "Mostrar historial de conversaciones"}
                title="Historial y búsqueda"
                className="pressable glass-pill p-1.5 rounded-full text-fg-2 hover:text-fg shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70"
              >
                <PanelLeft className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
              {conversationMenu}
            </div>

            <span className="chat-bar__count text-[10.5px] text-fg-3 shrink-0">
              {messages.length > 0 ? plural(messages.length, "mensaje", "mensajes") : "Conversación nueva"}
            </span>
            {design === "juguete" && !callActive && (
              <button
                type="button"
                onClick={openCallScreen}
                aria-label="Iniciar llamada de voz"
                className="chat-call-head pressable"
              >
                <Phone className="w-4 h-4" aria-hidden="true" />
                Llamar
              </button>
            )}
          </div>

          <div ref={chatScrollRef} className="chat-scroll flex-1 min-h-0 overflow-y-auto px-4 sm:px-8 py-4 sm:py-6">
            {messages.length === 0 ? (
              <div className="h-full max-w-2xl mx-auto flex flex-col items-center justify-center text-center gap-5 py-6 animate-specialist-enter">
                <div className="space-y-1.5">
                  <h1 className="font-display text-2xl sm:text-3xl font-medium tracking-tight text-fg">
                    {getSpanishGreeting()}
                  </h1>
                  <p className="text-xs sm:text-sm text-fg-2 max-w-md mx-auto leading-relaxed">
                    Tu equipo está vivo <span className="hidden md:inline">a la izquierda</span><span className="md:hidden">aquí arriba</span>. Pídeme citas, gastos, notas, gráficas interactivas o mejoras en el proyecto.
                  </p>
                </div>

                <SuggestionChips onPick={handleSuggestion} />
                <p className="text-[11px] text-fg-3">
                  Escribe <kbd className="font-mono text-fg-2">@</kbd> para hablar con un especialista o{" "}
                  <kbd className="font-mono text-fg-2">/</kbd> para comandos.
                </p>
              </div>
            ) : (
              <div className="max-w-3xl mx-auto w-full space-y-5 pb-2">
                {messages.map((m, idx) => {
                  const prev = idx > 0 ? messages[idx - 1] : null;
                  const showContextBoundary = Boolean(m.in_active_context && prev && !prev.in_active_context);
                  return (
                    <ChatMessageBubble
                      key={m.id}
                      message={m}
                      showContextBoundary={showContextBoundary}
                      maxHistoryContext={maxHistoryContext}
                      onPlayVoice={handlePlayMessageVoice}
                      onOpenVisual={setFullscreenVisual}
                      onOpenNote={handleOpenNote}
                      onOpenCalendar={handleOpenCalendar}
                    />
                  );
                })}

                {pendingConfs.length > 0 && avatarState !== "thinking" && avatarState !== "working" && (
                  <div className="space-y-2">
                    {pendingConfs.map((c) => (
                      <ConfirmationCard key={c.confirmation_id} confirmation={c} onResolve={handleResolveConfirmation} />
                    ))}
                  </div>
                )}

                {(avatarState === "thinking" || avatarState === "working") && (
                  <div
                    aria-live="polite"
                    data-agent-live-card=""
                    className="live-card w-full bg-fg/[0.03] border border-amber-400/25 rounded-2xl px-4 sm:px-5 py-3.5 text-sm text-fg animate-specialist-enter space-y-3"
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2 min-w-0">
                        <Loader2 className="w-4 h-4 text-ink-amber animate-spin shrink-0" aria-hidden="true" />
                        <span className="text-xs font-medium text-ink-amber truncate">
                          {activeToolLabel || "Ian coordinando al equipo…"}
                        </span>
                      </div>
                      <span className="font-mono-tabular text-[11px] text-fg-2 shrink-0">
                        {thinkingElapsedSec}s
                      </span>
                    </div>

                    {thinkingElapsedSec >= 20 && (
                      <p className="text-[11px] text-fg-2">
                        Está tardando más de lo normal: el modelo de IA puede estar saturado y estoy reintentando
                        con otro. Sigue trabajando.
                      </p>
                    )}

                    {processSteps.length > 0 && (
                      <div className="space-y-1.5">
                        {processSteps.map((st) => {
                          const prof =
                            st.agent && st.agent in ROLE_PROFILES
                              ? ROLE_PROFILES[st.agent as keyof typeof ROLE_PROFILES]
                              : ROLE_PROFILES.orchestrator;
                          return (
                            <div key={st.id} className="flex items-center justify-between gap-2 text-xs">
                              <span className="flex items-center gap-2 min-w-0">
                                {st.status === "active" ? (
                                  <span
                                    className="w-1.5 h-1.5 rounded-full animate-ping shrink-0"
                                    style={{ backgroundColor: prof.color }}
                                  />
                                ) : st.status === "error" ? (
                                  <AlertCircle className="w-3.5 h-3.5 text-ink-rose shrink-0" aria-label="Falló" />
                                ) : (
                                  <CheckCircle2 className="w-3.5 h-3.5 text-ink-emerald shrink-0" aria-hidden="true" />
                                )}
                                <span
                                  className={`truncate ${
                                    st.status === "active" ? "text-fg font-medium" : "text-fg-2"
                                  }`}
                                >
                                  {st.label}
                                </span>
                              </span>
                              {st.background && (
                                <span className="px-2 py-0.5 rounded-full text-[10px] bg-amber-500/15 border border-amber-400/30 text-ink-amber shrink-0">
                                  en paralelo
                                </span>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {streamingContent && (
                      <div className="pt-2 border-t border-fg/8 chat-markdown leading-relaxed">
                        <div className="mb-1.5">
                          <AgentTitle
                            name={(ROLE_PROFILES[streamingAgent as keyof typeof ROLE_PROFILES] || ROLE_PROFILES.orchestrator).name}
                            profession={(ROLE_PROFILES[streamingAgent as keyof typeof ROLE_PROFILES] || ROLE_PROFILES.orchestrator).profession}
                            color={(ROLE_PROFILES[streamingAgent as keyof typeof ROLE_PROFILES] || ROLE_PROFILES.orchestrator).color}
                            compact
                          />
                        </div>
                        <MarkdownContent content={streamingContent} />
                      </div>
                    )}

                    {streamingArtifacts.length > 0 && (
                      <div className="space-y-3">
                        {streamingArtifacts.map((art) => (
                          <InlineChatVisual key={art.artifact_id} artifact={art} onExpand={setFullscreenVisual} />
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Sticky Centered Composer */}
          <div className="chat-composer-wrap w-full max-w-3xl mx-auto px-3 sm:px-8 pb-2 md:pb-[max(1rem,var(--sab))] pt-1.5 sm:pt-2 shrink-0 space-y-2">
            {liveJobsSnap.running.filter((j) => j.mode === "background").length > 0 && (
              <div className="flex flex-wrap items-center gap-2">
                {liveJobsSnap.running
                  .filter((j) => j.mode === "background")
                  .map((job: LiveAgentJob) => {
                    const prof =
                      job.agent_name in ROLE_PROFILES
                        ? ROLE_PROFILES[job.agent_name as keyof typeof ROLE_PROFILES]
                        : ROLE_PROFILES.orchestrator;
                    return (
                      <button
                        key={job.job_id}
                        type="button"
                        onClick={() => openAgentInspector(job.agent_name)}
                        className="pressable glass-pill px-3 py-1 rounded-full text-[11px] flex items-center gap-2 border-amber-400/30 hover:border-amber-400/60"
                      >
                        <Loader2 className="w-3 h-3 animate-spin" style={{ color: prof.color }} />
                        <span className="text-fg">
                          {prof.name} en segundo plano
                          {job.current_tool ? ` · ${job.current_tool}` : ""}
                        </span>
                        <span className="font-mono-tabular text-[10px] text-fg-2">
                          {(job.elapsed_ms / 1000).toFixed(1)}s
                        </span>
                      </button>
                    );
                  })}
              </div>
            )}
            {chatNotice && (
              <div
                role="status"
                className="flex items-center justify-between gap-2 px-3 py-1.5 rounded-xl bg-sky-500/10 border border-sky-400/25 text-xs text-ink-sky"
              >
                <span className="truncate">{chatNotice}</span>
                <button
                  type="button"
                  onClick={() => setChatNotice(null)}
                  aria-label="Cerrar aviso"
                  className="p-0.5 rounded hover:bg-fg/10 text-fg-2 hover:text-fg"
                >
                  <X className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              </div>
            )}

            {pendingMediaFile && (
              <div className="mb-2 flex items-center justify-between gap-2 px-3 py-1.5 rounded-xl bg-amber-500/10 border border-amber-400/25 text-xs text-ink-amber">
                <span className="truncate">
                  📎 {pendingMediaFile.name} ({Math.max(1, Math.round(pendingMediaFile.size / 1024))} KB)
                </span>
                <button
                  type="button"
                  onClick={() => setPendingMediaFile(null)}
                  aria-label="Quitar archivo adjunto"
                  className="p-0.5 rounded hover:bg-fg/10 text-fg-2 hover:text-fg"
                >
                  <X className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              </div>
            )}

            {design !== "teatro" && !callActive && (
              <div role="group" aria-label="Atajos del compositor" className="composer-chips no-scrollbar">
                {MENTIONABLE_AGENTS.map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => {
                      setInputText(`@${mentionHandle(a.name)} `);
                      composerInputRef.current?.focus();
                    }}
                    className="composer-chip pressable"
                    data-agent-tint={a.id}
                  >
                    @{a.name}
                  </button>
                ))}
                {["/gasto", "/pendientes", "/briefing", "/buscar"].map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => {
                      setInputText(`${c} `);
                      composerInputRef.current?.focus();
                    }}
                    className="composer-chip composer-chip--cmd pressable"
                  >
                    {c}
                  </button>
                ))}
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                sendTextMessage();
              }}
              className="chat-composer relative glass-pill rounded-full px-3 py-2 flex items-center gap-2 shadow-2xl focus-within:border-accent/45"
            >
              {!callActive && <ComposerAssistMenu assist={composerAssist} />}
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*,audio/*,.csv,.tsv,.xlsx,.xls,.json,.jsonl"
                className="hidden"
                onChange={(e) => {
                  const chosen = e.target.files?.[0] || null;
                  if (chosen) setPendingMediaFile(chosen);
                  e.target.value = "";
                }}
              />
              {!callActive && (
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  aria-label="Adjuntar imagen, audio o datos"
                  title="Adjuntar foto, audio o datos (CSV/Excel) para que Natalia los analice"
                  className="pressable p-2 rounded-full text-fg-2 hover:text-ink-amber hover:bg-fg/5 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                >
                  <Paperclip className="w-4 h-4" aria-hidden="true" />
                </button>
              )}
              {!callActive && !livePanelOpen && <VoiceNoteRecorder onSend={submitAudioBlob} />}
              <button
                type="button"
                onClick={callActive ? hangUpCall : openCallScreen}
                aria-label={callActive ? "Colgar llamada en vivo" : "Iniciar llamada de voz"}
                aria-pressed={callActive}
                className={`composer-call pressable px-3 py-2 rounded-full flex items-center gap-1.5 text-xs font-medium shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/75 ${
                  callActive
                    ? "bg-rose-500/25 text-ink-rose border border-rose-400/50 animate-pulse"
                    : "text-fg-2 hover:text-ink-sky hover:bg-fg/5"
                }`}
                title={
                  callActive
                    ? "Colgar llamada en vivo"
                    : "Iniciar llamada de voz (detecta cuando hablas y te responde hablando)"
                }
              >
                {callActive ? <PhoneOff className="w-4 h-4" aria-hidden="true" /> : <Phone className="w-4 h-4" aria-hidden="true" />}
                <span className="hidden sm:inline">{callActive ? "Colgar" : "Llamar"}</span>
              </button>

              {callActive ? (
                <div className="flex-1 flex items-center gap-2.5 px-2 min-w-0">
                  <div
                    className="flex-1 h-7 flex items-center justify-center gap-1 px-1"
                    aria-hidden="true"
                    title={callMicLabel ? `Micrófono activo: ${callMicLabel}` : "Micrófono activo"}
                  >
                    {Array.from({ length: 11 }).map((_, idx) => (
                      <div
                        key={idx}
                        ref={(el) => {
                          voiceBarRefs.current[idx] = el;
                        }}
                        className="w-1 h-6 rounded-full transition-colors duration-150"
                        style={{
                          transform: "scaleY(0.22)",
                          transformOrigin: "center",
                          backgroundColor: callSpeakingDetected ? "#E89B48" : "#64748B",
                        }}
                      />
                    ))}
                  </div>
                  <span className="text-xs text-fg-2 shrink-0 max-w-[200px] truncate" aria-live="polite">
                    {avatarState === "speaking"
                      ? "Respondiendo…"
                      : avatarState === "thinking"
                        ? "Procesando…"
                        : callSpeakingDetected
                          ? `Captando (${callSpeechSec.toFixed(1)}s)…`
                          : callHint || "Habla cuando quieras"}
                  </span>
                  {callSpeakingDetected && (
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={flushCallSegmentNow}
                        className="pressable px-2.5 py-1 rounded-full bg-amber-500/25 border border-amber-400/40 text-ink-amber text-[11px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                      >
                        Enviar
                      </button>
                      <button
                        type="button"
                        onClick={discardCallSegment}
                        className="pressable px-2 py-1 rounded-full bg-fg/5 border border-fg/10 text-fg-2 text-[11px] hover:text-fg"
                        title="Descartar audio capturado"
                      >
                        Descartar
                      </button>
                    </div>
                  )}
                </div>
              ) : (
                <input
                  ref={composerInputRef}
                  type="text"
                  enterKeyHint="send"
                  aria-label="Escribe un mensaje para Ian"
                  autoComplete="off"
                  value={inputText}
                  role="combobox"
                  aria-expanded={composerAssist.open}
                  aria-autocomplete="list"
                  onKeyDown={(e) => {
                    composerAssist.onKeyDown(e);
                  }}
                  onFocus={() => {
                    if (avatarState === "idle") setAvatarState("listening");
                  }}
                  onBlur={() => {
                    if (avatarState === "listening" && !callActive) setAvatarState("idle");
                  }}
                  onChange={(e) => {
                    setInputText(e.target.value);
                    if (!callActive && avatarState !== "thinking" && avatarState !== "working" && avatarState !== "speaking") {
                      setAvatarState(e.target.value.trim() ? "listening" : "idle");
                    }
                  }}
                  placeholder="Escríbele a Ian…"
                  className="flex-1 bg-transparent text-base md:text-sm text-fg placeholder:text-fg-3 px-1.5 sm:px-2 focus:outline-none min-w-0"
                />
              )}

              {avatarState === "speaking" && (
                <button
                  type="button"
                  onClick={() => stopAudioPlayback(true)}
                  aria-label="Cortar voz del agente"
                  className="pressable min-w-[40px] min-h-[40px] flex items-center justify-center rounded-full bg-rose-500/20 text-ink-rose border border-rose-400/40 hover:bg-rose-500/30 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/75"
                  title="Cortar voz del agente"
                >
                  <VolumeX className="w-4 h-4" aria-hidden="true" />
                </button>
              )}

              {!callActive && (
                <button
                  type="submit"
                  disabled={(!inputText.trim() && !pendingMediaFile) || avatarState === "thinking" || avatarState === "working"}
                  aria-label="Enviar mensaje"
                  className="composer-send pressable min-w-[42px] min-h-[42px] flex items-center justify-center rounded-full bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/35 text-ink-amber disabled:opacity-40 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                  title="Enviar mensaje"
                >
                  <Send className="w-4 h-4" aria-hidden="true" />
                </button>
              )}
            </form>
          </div>

          </div>
        </section>
      </main>

      <MobileTabBar
        page={page}
        openDrawer={openDrawer}
        groups={DRAWER_MENU_GROUPS}
        design={design}
        unread={unreadCount}
        onSearch={() => setPaletteOpen(true)}
        onPage={(p) => {
          setOpenDrawer(null);
          setPage(p);
        }}
        onDrawer={(kind) => {
          if (openDrawer !== kind) toggleDrawer(kind);
        }}
      />

      {historySidebar}

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        design={designId}
        theme={themeId}
        conversations={conversations}
        activeSessionId={activeSessionId}
        onNavigate={handleNavigate}
        onInspectAgent={(role) => void openAgentInspector(role)}
        onOpenNote={selectNote}
        onSelectConversation={(sid) => {
          setPage("chat");
          handleSelectConversation(sid);
        }}
        onNewConversation={() => {
          setPage("chat");
          void handleCreateConversation();
        }}
        onCall={openCallScreen}
        onOpenHistory={() => {
          setPage("chat");
          openSearchHistory();
        }}
        onSetAppearance={(d, t) => void handleSetAppearance(d, t)}
        onPopOut={wins.enabled ? (id) => popOut(id) : undefined}
      />

      <AgentSwarmLayer
        enabled={swarmEnabled}
        state={avatarState}
        activeAgents={activeAgents}
        steps={processSteps}
        roamRef={chatSectionRef}
        onLanesAvailable={setSwarmLanesOk}
        onSpritesChange={setSwarmRoles}
        onInspectAgent={openAgentInspector}
      />

      {/* Animated backdrop for slide-over drawers */}
      {backdropPresence.mounted && (
        <div
          className={`drawer-backdrop fixed inset-0 z-30 bg-black/45 backdrop-blur-[2px] ${
            backdropPresence.state === "open" ? "opacity-100" : "opacity-0"
          }`}
          onClick={() => setOpenDrawer(null)}
          aria-hidden="true"
        />
      )}

      <Suspense fallback={null}>
        <CalendarDrawer
          open={openDrawer === "calendar"}
          {...calendarPanelProps}
          onClose={() => setOpenDrawer(null)}
          onRefresh={() => fetchCalendar(calendarView, calendarAnchor)}
        />

        <FinancesDrawer
          open={openDrawer === "finances"}
          {...financesPanelProps}
          onRefresh={() => fetchFinances(selectedMonth)}
          onClose={() => setOpenDrawer(null)}
        />

        <SchedulesDrawer open={openDrawer === "schedules"} onClose={() => setOpenDrawer(null)} />
        <WorkshopDrawer open={openDrawer === "workshop"} onClose={() => setOpenDrawer(null)} />

        <BackendDrawer open={openDrawer === "backend"} {...backendPanelProps} onClose={() => setOpenDrawer(null)} />

        <SettingsDrawer
          open={openDrawer === "settings"}
          settings={runtimeSettings}
          onSave={handleSaveSettings}
          onRefreshQuotas={() => fetchSettings(true)}
          onClose={() => setOpenDrawer(null)}
        />

        <NotificationsDrawer open={openDrawer === "notifications"} {...notificationsPanelProps} onClose={() => setOpenDrawer(null)} />

        <AgentInspectorModal
          open={inspectorOpen}
          loading={inspectorLoading}
          agent={inspectedAgent}
          runtimeSettings={runtimeSettings}
          onClose={() => setInspectorOpen(false)}
          onQuickAsk={(prompt) => sendTextMessage(prompt)}
          onSavePrompt={async (agentId, customInstructions) => {
            const res = await fetch(`/api/agents/${encodeURIComponent(agentId)}/prompt`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ custom_instructions: customInstructions }),
            });
            if (res.ok) {
              const refreshed = await fetch(`/api/agents/${encodeURIComponent(agentId)}`);
              if (refreshed.ok) setInspectedAgent(await refreshed.json());
            }
          }}
          onUpdateControl={async (agentId, updates) => {
            const patchBody: Record<string, unknown> = {};
            if (updates.model) patchBody.agent_models = { [agentId]: updates.model };
            if (updates.thinkingLevel) patchBody.agent_thinking_levels = { [agentId]: updates.thinkingLevel };
            const res = await fetch("/api/settings", {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(patchBody),
            });
            if (res.ok) {
              const cfg: RuntimeSettingsResponse = await res.json();
              setRuntimeSettings(cfg);
              const refreshed = await fetch(`/api/agents/${encodeURIComponent(agentId)}`);
              if (refreshed.ok) setInspectedAgent(await refreshed.json());
            }
          }}
          onCancelJob={async (jobId) => {
            await fetch(`/api/agents/live/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
            fetchLiveAgents();
            if (inspectedAgent?.id) {
              const refreshed = await fetch(`/api/agents/${encodeURIComponent(inspectedAgent.id)}`);
              if (refreshed.ok) setInspectedAgent(await refreshed.json());
            }
          }}
          onResolveConfirmation={handleResolveConfirmation}
        />

        <VisualArtifactModal artifact={fullscreenVisual} onClose={() => setFullscreenVisual(null)} />
      </Suspense>

      <WindowLayer />
    </div>
    </PopoutProvider>
  );
}

export default App;
