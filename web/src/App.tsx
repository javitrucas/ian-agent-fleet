import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  BarChart3,
  Bell,
  ChevronDown,
  ChevronUp,
  LayoutGrid,
  MessageSquare,
  Phone,
  PhoneOff,
  Send,
  Volume2,
  VolumeX,
} from "lucide-react";
import { AgentTitle } from "./components/AgentTitle";
import type { CalendarViewMode } from "./components/CalendarDrawer";
import { IanFace, ROLE_PROFILES, type ProcessStep } from "./components/IanFace";
import { ConfirmClearButton, usePresence } from "./components/uiMotion";
import { LiveCallController } from "./utils/liveCallAudio";
import type {
  AgentDetailResponse,
  AvatarState,
  BackendOverviewResponse,
  CalendarEventItem,
  CalendarResponse,
  ChatHistoryResponse,
  ChatMessageRecord,
  DrawerKind,
  FinancesDashboardResponse,
  NoteDetailResponse,
  NotesGraphResponse,
  NotesListResponse,
  NotificationsResponse,
  PendingConfirmation,
  RuntimeSettingsResponse,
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
const NotesDrawer = lazy(() =>
  import("./components/NotesDrawer").then((m) => ({ default: m.NotesDrawer })),
);
const NotificationsDrawer = lazy(() =>
  import("./components/NotificationsDrawer").then((m) => ({ default: m.NotificationsDrawer })),
);
const SettingsDrawer = lazy(() =>
  import("./components/SettingsDrawer").then((m) => ({ default: m.SettingsDrawer })),
);
const StageArtifactCard = lazy(() =>
  import("./components/StageArtifactCard").then((m) => ({ default: m.StageArtifactCard })),
);
const VisualArtifactModal = lazy(() =>
  import("./components/VisualArtifactModal").then((m) => ({ default: m.VisualArtifactModal })),
);

const WEB_SESSION_ID = "web:local";

const DRAWER_MENU_ITEMS = [
  { id: "calendar", label: "Calendario", dot: "bg-sky-400" },
  { id: "notes", label: "Notas", dot: "bg-amber-400" },
  { id: "finances", label: "Finanzas", dot: "bg-emerald-400" },
  { id: "backend", label: "Backend & Gestión", dot: "bg-violet-400" },
  { id: "settings", label: "Configuración", dot: "bg-orange-400" },
] as const;

const QUICK_PROMPTS = [
  "¿Qué tengo hoy en agenda?",
  "Resumen de gastos del mes",
  "Últimas notas del vault",
] as const;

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
}

const ChatMessageBubble: React.FC<ChatMessageBubbleProps> = React.memo(
  ({ message: m, showContextBoundary, maxHistoryContext, onPlayVoice, onOpenVisual }) => {
    const prof = m.agent_id
      ? ROLE_PROFILES[m.agent_id as keyof typeof ROLE_PROFILES] || ROLE_PROFILES.orchestrator
      : ROLE_PROFILES.orchestrator;

    return (
      <div className="chat-message-item space-y-2">
        {showContextBoundary && (
          <div className="flex items-center gap-2 py-1 text-[10px] text-cyan-300 uppercase tracking-wider">
            <span className="flex-1 h-px bg-cyan-400/20" />
            <span>Contexto activo del agente (últimos {maxHistoryContext})</span>
            <span className="flex-1 h-px bg-cyan-400/20" />
          </div>
        )}

        <div className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}>
          <div
            className={`max-w-[90%] rounded-2xl px-3.5 py-2.5 text-xs sm:text-sm ${
              m.role === "user"
                ? "bg-cyan-500/15 border border-cyan-400/25 text-slate-100"
                : "bg-white/[0.04] border border-white/10 text-slate-100"
            } ${m.in_active_context ? "" : "opacity-60"}`}
          >
            <div className="flex items-center justify-between gap-3 mb-1">
              {m.role === "user" ? (
                <span className="text-[10px] text-cyan-300 font-medium">
                  Tú {m.is_voice ? "· Voz" : ""}
                </span>
              ) : (
                <AgentTitle name={prof.name} profession={prof.profession} color={prof.color} compact />
              )}

              {m.audio_b64 && m.audio_mime && (
                <button
                  type="button"
                  onClick={() =>
                    onPlayVoice(m.content, m.audio_b64!, m.audio_mime!, m.agents_used || [prof.id])
                  }
                  aria-label="Reproducir respuesta de voz"
                  className="pressable text-[10px] text-slate-400 hover:text-cyan-300 flex items-center gap-1 rounded p-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
                  title="Reproducir voz"
                >
                  <Volume2 className="w-3 h-3" aria-hidden="true" />
                </button>
              )}
            </div>

            {m.role === "user" ? (
              <p className="whitespace-pre-wrap leading-relaxed">{m.content}</p>
            ) : (
              <div className="chat-markdown leading-relaxed">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
              </div>
            )}

            {m.visual_artifacts && m.visual_artifacts.length > 0 && (
              <div className="mt-2 pt-2 border-t border-white/10 flex flex-wrap gap-2">
                {m.visual_artifacts.map((art) => (
                  <button
                    key={art.artifact_id}
                    type="button"
                    onClick={() => onOpenVisual(art)}
                    className="pressable inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 border border-rose-400/35 text-rose-100 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/70"
                  >
                    <BarChart3 className="w-3.5 h-3.5" aria-hidden="true" />
                    Mostrar en escena: {art.title}
                  </button>
                ))}
              </div>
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
  const [processSteps, setProcessSteps] = useState<ProcessStep[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [lastFailedText, setLastFailedText] = useState<string | null>(null);

  const [inputText, setInputText] = useState("");
  const [messages, setMessages] = useState<ChatMessageRecord[]>([]);
  const [maxHistoryContext, setMaxHistoryContext] = useState(12);
  const [chatExpanded, setChatExpanded] = useState(false);
  const [pendingConfs, setPendingConfs] = useState<PendingConfirmation[]>([]);

  const [openDrawer, setOpenDrawer] = useState<DrawerKind>(null);
  const [menuOpen, setMenuOpen] = useState(false);

  // Settings & theme
  const [runtimeSettings, setRuntimeSettings] = useState<RuntimeSettingsResponse | null>(null);

  // Modals (Agent Inspector & Natalia Visual Popup)
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorLoading, setInspectorLoading] = useState(false);
  const [inspectedAgent, setInspectedAgent] = useState<AgentDetailResponse | null>(null);
  const [activeVisual, setActiveVisual] = useState<VisualArtifactItem | null>(null);
  const [fullscreenVisual, setFullscreenVisual] = useState<VisualArtifactItem | null>(null);

  // Drawer states
  const [calendarData, setCalendarData] = useState<CalendarResponse | null>(null);
  const [calendarLoading, setCalendarLoading] = useState(false);
  const [calendarView, setCalendarView] = useState<CalendarViewMode>("month");
  const [calendarAnchor, setCalendarAnchor] = useState<Date>(() => new Date());

  const [notesList, setNotesList] = useState<NotesListResponse | null>(null);
  const [notesGraph, setNotesGraph] = useState<NotesGraphResponse | null>(null);
  const [notesLoading, setNotesLoading] = useState(false);
  const [activeFolder, setActiveFolder] = useState("");
  const [selectedNote, setSelectedNote] = useState<NoteDetailResponse | null>(null);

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
  const activeFolderRef = useRef(activeFolder);
  activeFolderRef.current = activeFolder;
  const selectedMonthRef = useRef(selectedMonth);
  selectedMonthRef.current = selectedMonth;
  const selectedNoteRef = useRef(selectedNote);
  selectedNoteRef.current = selectedNote;

  const calendarAbortRef = useRef<AbortController | null>(null);
  const notesAbortRef = useRef<AbortController | null>(null);
  const financesAbortRef = useRef<AbortController | null>(null);

  const liveCallRef = useRef<LiveCallController | null>(null);
  const callBusySendingRef = useRef(false);

  // Presence states for animated dropdown, backdrop, and chat panel
  const menuPresence = usePresence(menuOpen, 160);
  const backdropPresence = usePresence(openDrawer !== null, 220);
  const chatPresence = usePresence(chatExpanded && messages.length > 0, 190);

  // Apply theme CSS attribute and browser theme-color
  useEffect(() => {
    const theme = runtimeSettings?.theme || "dark";
    document.documentElement.setAttribute("data-theme", theme);
    const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
    if (meta) {
      meta.content = theme === "light" ? "#f7f4ee" : "#100f14";
    }
  }, [runtimeSettings?.theme]);

  const fetchChatHistory = useCallback(async () => {
    try {
      const res = await fetch(`/api/chat/history?session_id=${encodeURIComponent(WEB_SESSION_ID)}&limit=80`);
      if (res.ok) {
        const data: ChatHistoryResponse = await res.json();
        setMessages(data.messages || []);
        setMaxHistoryContext(data.max_history_messages || 12);
      }
    } catch {
      // ignore initial offline error
    }
  }, []);

  const fetchSettings = useCallback(async () => {
    try {
      const res = await fetch("/api/settings");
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

  useEffect(() => {
    fetchSettings();
    fetchChatHistory();
    fetchNotifications();
    const timer = window.setInterval(fetchNotifications, 30000);
    return () => window.clearInterval(timer);
  }, [fetchSettings, fetchChatHistory, fetchNotifications]);

  // Auto-scroll conversation panel
  useEffect(() => {
    if (chatExpanded && chatScrollRef.current) {
      chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
    }
  }, [messages, chatExpanded]);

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

  // Global Escape (for voice / dropdown / stage artifact) + outside click for dropdown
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
          return;
        }
        if (activeVisual && !openDrawer && !inspectorOpen && !fullscreenVisual) {
          setActiveVisual(null);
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
  }, [activeVisual, fullscreenVisual, inspectorOpen, menuOpen, openDrawer, stopAudioPlayback]);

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

      if (runtimeSettings?.voice_reply_policy === "always") {
        setAvatarState("speaking");
        const durationMs = Math.min(4500, Math.max(1200, replyText.length * 22));
        speakingTimeoutRef.current = window.setTimeout(finish, durationMs);
      } else {
        setAvatarState("speaking");
        speakingTimeoutRef.current = window.setTimeout(finish, 1800);
      }
    },
    [runtimeSettings?.voice_reply_policy, stopAudioPlayback],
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
        )}&max_results=250&session_id=${encodeURIComponent(WEB_SESSION_ID)}`,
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

  const fetchNotes = useCallback(async (folder = activeFolderRef.current) => {
    notesAbortRef.current?.abort();
    const ctrl = new AbortController();
    notesAbortRef.current = ctrl;
    setNotesLoading(true);
    try {
      const [res, graphRes] = await Promise.all([
        fetch(`/api/notes?folder=${encodeURIComponent(folder)}`, { signal: ctrl.signal }),
        fetch(`/api/notes/graph?folder=${encodeURIComponent(folder)}`, { signal: ctrl.signal }),
      ]);
      if (graphRes.ok) {
        setNotesGraph(await graphRes.json());
      }
      if (res.ok) {
        const list: NotesListResponse = await res.json();
        setNotesList(list);
        if (list.notes.length > 0 && !selectedNoteRef.current) {
          const detailRes = await fetch(`/api/notes/content?path=${encodeURIComponent(list.notes[0].path)}`, {
            signal: ctrl.signal,
          });
          if (detailRes.ok) setSelectedNote(await detailRes.json());
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        // ignore
      }
    } finally {
      if (notesAbortRef.current === ctrl) setNotesLoading(false);
    }
  }, []);

  const selectNote = useCallback(async (path: string) => {
    const res = await fetch(`/api/notes/content?path=${encodeURIComponent(path)}`);
    if (res.ok) setSelectedNote(await res.json());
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

  const toggleDrawer = (kind: Exclude<DrawerKind, null>) => {
    setMenuOpen(false);
    if (openDrawer === kind) {
      setOpenDrawer(null);
      return;
    }
    setOpenDrawer(kind);
    if (kind === "calendar") fetchCalendar(calendarView, calendarAnchor);
    if (kind === "notes") fetchNotes(activeFolder);
    if (kind === "finances") fetchFinances(selectedMonth);
    if (kind === "backend") fetchBackend();
    if (kind === "settings") fetchSettings();
    if (kind === "notifications") fetchNotifications();
  };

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

  const handleClearHistory = useCallback(async () => {
    await fetch(`/api/chat/history?session_id=${encodeURIComponent(WEB_SESSION_ID)}`, { method: "DELETE" });
    setMessages([]);
    setPendingConfs([]);
    if (openDrawerRef.current === "backend") fetchBackend();
  }, [fetchBackend]);

  const handleResolveConfirmation = async (id: number, approve: boolean, allowOverlap = false) => {
    setAvatarState("thinking");
    setActiveAgents(["calendar"]);
    setActiveToolLabel("Claudia procesando confirmación…");
    try {
      const res = await fetch(`/api/confirmations/${id}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: WEB_SESSION_ID, approve, allow_overlap: allowOverlap }),
      });
      const data = await res.json();
      setPendingConfs(data.pending_confirmations || []);
      await fetchChatHistory();
      playReplyVoice(data.reply, null, null, ["calendar"]);
      if (openDrawerRef.current === "calendar") fetchCalendar();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Error resolviendo confirmación");
      setAvatarState("error");
    }
  };

  const refreshOpenDrawer = useCallback(() => {
    fetchNotifications();
    const d = openDrawerRef.current;
    if (d === "calendar") fetchCalendar();
    if (d === "notes") fetchNotes();
    if (d === "finances") fetchFinances();
    if (d === "backend") fetchBackend();
  }, [fetchBackend, fetchCalendar, fetchFinances, fetchNotes, fetchNotifications]);

  const sendTextMessage = async (overrideText?: string) => {
    const text = (overrideText ?? inputText).trim();
    if (!text || avatarState === "thinking") return;

    stopAudioPlayback(false);
    if (!overrideText) setInputText("");
    setErrorMsg(null);
    setLastFailedText(null);
    setPendingConfs([]);
    setProcessSteps([{ id: "init", label: "Ian analizando petición", status: "active" }]);
    setActiveToolLabel("Ian analizando petición…");
    setAvatarState("thinking");
    setActiveAgents(["orchestrator"]);
    setChatExpanded(true);

    const tempUserId = `tmp-u-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: tempUserId,
        role: "user",
        content: text,
        created_at: new Date().toISOString(),
        in_active_context: true,
      },
    ]);

    const seenSpecialists: string[] = [];

    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          session_id: WEB_SESSION_ID,
          speak: null,
        }),
      });
      if (!response.ok || !response.body) throw new Error("No se pudo conectar con el servidor de Ian.");

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop() || "";

        for (const raw of events) {
          if (!raw.startsWith("data: ")) continue;
          const payload = JSON.parse(raw.slice(6));

          if (payload.type === "agent_batch" && Array.isArray(payload.agents)) {
            for (const a of payload.agents) {
              if (!seenSpecialists.includes(a)) seenSpecialists.push(a);
            }
            setActiveAgents([...seenSpecialists]);
          } else if (payload.type === "agent_start" || payload.type === "agent") {
            const ag = payload.agent as string;
            if (ag && ag !== "orchestrator" && !seenSpecialists.includes(ag)) {
              seenSpecialists.push(ag);
            }
            setActiveAgents(seenSpecialists.length > 0 ? [...seenSpecialists] : ["orchestrator"]);
            const prof = ROLE_PROFILES[ag as keyof typeof ROLE_PROFILES];
            const label = prof ? `${prof.name} (${prof.profession}) trabajando` : ag;
            setActiveToolLabel(label);
            setProcessSteps((prev) => {
              const last = prev[prev.length - 1];
              if (last && last.agent === ag && last.label === label && last.status === "active") {
                return prev;
              }
              return [
                ...prev.map((s) => (s.status === "active" ? { ...s, status: "done" as const } : s)),
                { id: `${ag}-${Date.now()}`, label, agent: ag, status: "active" },
              ];
            });
          } else if (payload.type === "tool_call") {
            const prof = ROLE_PROFILES[payload.agent as keyof typeof ROLE_PROFILES];
            const toolText = `${prof ? prof.name : payload.agent}: ${payload.tool}`;
            setActiveToolLabel(toolText);
            setProcessSteps((prev) => [
              ...prev.map((s) => (s.status === "active" ? { ...s, status: "done" as const } : s)),
              { id: `tool-${Date.now()}`, label: toolText, agent: payload.agent, status: "active" },
            ]);
          } else if (payload.type === "tts_start") {
            setActiveToolLabel("Sintetizando audio…");
          } else if (payload.type === "reply") {
            setActiveToolLabel(null);
            setProcessSteps([]);
            setPendingConfs(payload.pending_confirmations || []);

            const artifacts: VisualArtifactItem[] = Array.isArray(payload.visual_artifacts)
              ? payload.visual_artifacts
              : [];
            const usedAgents: string[] = Array.isArray(payload.agents_used) ? payload.agents_used : [];
            const primaryAgent = payload.primary_agent || "orchestrator";
            const msgId = `tmp-a-${Date.now()}`;

            setMessages((prev) => [
              ...prev,
              {
                id: msgId,
                role: "assistant",
                content: payload.reply,
                created_at: new Date().toISOString(),
                in_active_context: true,
                agent_id: primaryAgent,
                agents_used: usedAgents,
                visual_artifacts: artifacts,
                audio_b64: payload.audio_b64,
                audio_mime: payload.audio_mime,
              },
            ]);

            if (artifacts.length > 0) {
              setActiveVisual(artifacts[0]);
            }

            if (payload.audio_b64 || !payload.tts_pending) {
              playReplyVoice(payload.reply, payload.audio_b64, payload.audio_mime, usedAgents);
            }
            refreshOpenDrawer();
          } else if (payload.type === "reply_audio") {
            setActiveToolLabel(null);
            const usedAgents: string[] = Array.isArray(payload.agents_used) ? payload.agents_used : [];
            let latestReply = "";
            setMessages((prev) => {
              const copy = [...prev];
              for (let i = copy.length - 1; i >= 0; i--) {
                if (copy[i].role === "assistant") {
                  latestReply = copy[i].content;
                  copy[i] = { ...copy[i], audio_b64: payload.audio_b64, audio_mime: payload.audio_mime };
                  break;
                }
              }
              return copy;
            });
            if (payload.audio_b64 && payload.audio_mime) {
              playReplyVoice(latestReply, payload.audio_b64, payload.audio_mime, usedAgents);
            }
          } else if (payload.type === "error") {
            throw new Error(payload.message || "Error interno procesando la petición.");
          }
        }
      }
    } catch (err) {
      setActiveToolLabel(null);
      setActiveAgents([]);
      setProcessSteps([]);
      setLastFailedText(text);
      setErrorMsg(err instanceof Error ? err.message : "Error inesperado de conexión.");
      setAvatarState("error");
    }
  };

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
      setChatExpanded(true);

      try {
        const ext = blob.type.includes("wav") ? "wav" : "webm";
        const form = new FormData();
        form.append("audio", blob, `call_turn.${ext}`);
        form.append("session_id", WEB_SESSION_ID);

        const res = await fetch("/api/chat/audio", { method: "POST", body: form });
        if (!res.ok) throw new Error("Error procesando el turno de audio.");
        const data = await res.json();

        setActiveToolLabel(null);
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

        if (artifacts.length > 0) setActiveVisual(artifacts[0]);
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
      callBusySendingRef.current || avatarState === "thinking" || avatarState === "speaking",
    );
  }, [avatarState, callActive]);

  const startLiveCall = async () => {
    if (callActive) {
      hangUpCall();
      return;
    }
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
      callActiveRef.current = false;
      liveCallRef.current = null;
      setErrorMsg("No se pudo acceder al micrófono. Revisa los permisos del navegador.");
      setAvatarState("error");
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
      notesAbortRef.current?.abort();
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
  const stageCovered = openDrawer !== null || inspectorOpen || Boolean(fullscreenVisual);
  const activeLeadId = activeAgents[activeAgents.length - 1] || "orchestrator";
  const activeLead = ROLE_PROFILES[activeLeadId as keyof typeof ROLE_PROFILES] || ROLE_PROFILES.orchestrator;
  const showStageGreeting = !chatExpanded && avatarState === "idle" && !callActive && !activeVisual;

  return (
    <div className="relative h-dvh w-screen overflow-hidden flex flex-col justify-between">
      {/* Warm atmospheric spotlight layer */}
      <div aria-hidden="true" className="stage-spotlight pointer-events-none fixed inset-0 z-0" />

      {/* Top bar: subtle live identity + sleek compact dropdown menu */}
      <header className="relative z-20 flex items-center justify-between px-6 py-4 pt-[max(1rem,env(safe-area-inset-top))]">
        <div className="flex items-center gap-2.5 text-xs tracking-[0.18em] uppercase text-slate-400">
          <span
            aria-hidden="true"
            className="w-2 h-2 rounded-full transition-colors duration-300"
            style={{ backgroundColor: activeLead.color, boxShadow: `0 0 12px ${activeLead.color}` }}
          />
          <span translate="no" className="text-slate-200 font-medium">
            {activeLead.name}
          </span>
          <span className="hidden sm:inline text-[11px] tracking-normal normal-case text-slate-400">
            · {avatarState === "idle" ? "En escena" : avatarState === "listening" ? "Escuchando" : avatarState === "thinking" ? "Pensando" : avatarState === "speaking" ? "Hablando" : "Aviso"}
            {" · "}
            {voicePolicy === "always" ? "Voz siempre" : voicePolicy === "never" ? "Solo texto" : "Audio↔Voz"}
          </span>
        </div>

        {/* Sleek notifications bell + compact dropdown menu */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => toggleDrawer("notifications")}
            aria-label="Abrir buzón de avisos y recordatorios"
            className={`relative pressable glass-pill p-2 rounded-full flex items-center justify-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
              openDrawer === "notifications"
                ? "border-amber-400/50 text-amber-200 bg-white/10"
                : "text-slate-300 hover:text-white hover:border-white/25"
            }`}
          >
            <Bell className="w-4 h-4" aria-hidden="true" />
            {(notificationsData?.unread_count || 0) > 0 && (
              <span className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-amber-400 text-slate-950 text-[10px] font-semibold flex items-center justify-center leading-none shadow">
                {notificationsData!.unread_count > 9 ? "9+" : notificationsData!.unread_count}
              </span>
            )}
          </button>

          <div className="relative" ref={menuRef}>
            <button
              ref={menuTriggerRef}
              type="button"
              onClick={() => setMenuOpen((prev) => !prev)}
              aria-expanded={menuOpen}
              aria-haspopup="menu"
              aria-label="Abrir menú de vistas"
              className={`pressable glass-pill px-3 py-2 rounded-full flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75 ${
                menuOpen || openDrawer
                  ? "border-amber-400/50 text-amber-200 bg-white/10"
                  : "text-slate-300 hover:text-white hover:border-white/25"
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
                className="dropdown-panel absolute right-0 mt-2 w-52 glass-dropdown rounded-2xl p-1.5 shadow-2xl flex flex-col gap-0.5 z-30"
              >
                {DRAWER_MENU_ITEMS.map((item) => {
                  const isActive = openDrawer === item.id;
                  return (
                    <button
                      key={item.id}
                      role="menuitem"
                      type="button"
                      onClick={() => toggleDrawer(item.id)}
                      className={`pressable w-full text-left px-3.5 py-2.5 rounded-xl text-xs font-medium tracking-wide flex items-center justify-between focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/75 ${
                        isActive ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5 hover:text-white"
                      }`}
                    >
                      <span>{item.label}</span>
                      <span
                        aria-hidden="true"
                        className={`w-1.5 h-1.5 rounded-full ${item.dot} ${isActive ? "opacity-100" : "opacity-50"}`}
                      />
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </header>

      {/* Center focal point: Orbital multi-agent stage + live interactive artifact card */}
      <main className="relative z-10 flex-1 flex flex-col items-center justify-center px-4 sm:px-8 py-2 min-h-0 overflow-y-auto lg:overflow-hidden">
        <div
          className={`w-full max-w-6xl mx-auto ${
            activeVisual
              ? "grid grid-cols-1 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.15fr)] items-center gap-6 py-2"
              : "flex flex-col items-center justify-center"
          }`}
        >
          <div className="flex flex-col items-center justify-center min-w-0">
            <IanFace
              state={avatarState}
              activeAgents={activeAgents}
              activeToolLabel={activeToolLabel}
              steps={processSteps}
              errorMessage={errorMsg}
              voiceEnergyRef={voiceEnergyRef}
              auraRef={auraRef}
              callActive={callActive}
              paused={stageCovered}
              compactStage={Boolean(activeVisual)}
              chatOpen={chatExpanded && messages.length > 0}
              onInspectAgent={openAgentInspector}
              onRetry={lastFailedText ? () => sendTextMessage(lastFailedText) : undefined}
              onInterruptVoice={() => stopAudioPlayback(true)}
            />

            {showStageGreeting && (
              <div className="mt-1 text-center space-y-1 pointer-events-none animate-specialist-enter">
                <h1 className="font-display text-xl sm:text-2xl font-medium tracking-tight text-slate-100">
                  {getSpanishGreeting()}
                </h1>
                <p className="text-xs text-slate-400">
                  Tu equipo está en escena. Pulsa sobre cualquiera para ver su ficha o háblale a Ian.
                </p>
              </div>
            )}
          </div>

          {activeVisual && (
            <Suspense fallback={null}>
              <StageArtifactCard
                artifact={activeVisual}
                onExpand={() => setFullscreenVisual(activeVisual)}
                onClose={() => setActiveVisual(null)}
              />
            </Suspense>
          )}
        </div>
      </main>

      {/* Bottom: Quick chips, collapsible conversation history + floating input / live call bar */}
      <footer className="relative z-20 w-full max-w-3xl mx-auto px-4 pb-[max(1.25rem,env(safe-area-inset-bottom))] space-y-2.5">
        {showStageGreeting && (
          <div className="flex flex-wrap items-center justify-center gap-2 pb-0.5">
            {QUICK_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                onClick={() => sendTextMessage(prompt)}
                className="pressable glass-pill px-3.5 py-1.5 rounded-full text-xs text-slate-300 hover:text-white hover:border-amber-400/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
              >
                {prompt}
              </button>
            ))}
          </div>
        )}
        {/* Pending confirmations quick bar */}
        {pendingConfs.length > 0 && (
          <div className="glass-pill rounded-2xl px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 border-amber-400/35">
            <span className="text-xs text-amber-200">{pendingConfs[pendingConfs.length - 1].summary_text}</span>
            <div className="flex gap-2">
              {pendingConfs.map((c) => (
                <React.Fragment key={c.confirmation_id}>
                  <button
                    type="button"
                    onClick={() =>
                      handleResolveConfirmation(c.confirmation_id, true, c.action_type === "force_overlap")
                    }
                    className="pressable px-3 py-1 rounded-lg bg-emerald-500/20 border border-emerald-400/35 text-emerald-200 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400/70"
                  >
                    {c.action_type === "force_overlap" ? "Ignorar solapamiento" : "Confirmar"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleResolveConfirmation(c.confirmation_id, false, false)}
                    className="pressable px-3 py-1 rounded-lg bg-white/5 border border-white/10 text-slate-300 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
                  >
                    Cancelar
                  </button>
                </React.Fragment>
              ))}
            </div>
          </div>
        )}

        {/* Collapsible conversation drawer/panel */}
        {messages.length > 0 && (
          <div className="flex items-center justify-between px-1">
            <button
              type="button"
              aria-expanded={chatExpanded}
              onClick={() => setChatExpanded((v) => !v)}
              className="pressable glass-pill px-3 py-1 rounded-full text-[11px] text-slate-300 hover:text-white flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
            >
              <MessageSquare className="w-3 h-3 text-cyan-300" aria-hidden="true" />
              <span>
                Conversación ({messages.length} · ventana activa: {maxHistoryContext})
              </span>
              {chatExpanded ? <ChevronDown className="w-3 h-3" aria-hidden="true" /> : <ChevronUp className="w-3 h-3" aria-hidden="true" />}
            </button>

            {chatExpanded && <ConfirmClearButton onConfirm={handleClearHistory} variant="ghost" />}
          </div>
        )}

        {chatPresence.mounted && messages.length > 0 && (
          <div
            ref={chatScrollRef}
            data-state={chatPresence.state}
            className={`chat-panel glass-pill rounded-2xl p-3.5 overflow-y-auto space-y-3 shadow-2xl ${
              activeVisual ? "max-h-44" : "max-h-60"
            }`}
          >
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
                  onOpenVisual={setActiveVisual}
                />
              );
            })}
          </div>
        )}

        {/* Input + Live Call Bar */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendTextMessage();
          }}
          className="glass-pill rounded-full px-3 py-2 flex items-center gap-2 shadow-2xl focus-within:border-cyan-400/45"
        >
          {/* Call Mode toggle */}
          <button
            type="button"
            onClick={startLiveCall}
            aria-label={callActive ? "Colgar llamada en vivo" : "Iniciar llamada de voz"}
            aria-pressed={callActive}
            className={`pressable px-3 py-2 rounded-full flex items-center gap-1.5 text-xs font-medium shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/75 ${
              callActive
                ? "bg-rose-500/25 text-rose-200 border border-rose-400/50 animate-pulse"
                : "text-slate-300 hover:text-cyan-300 hover:bg-white/5"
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
              {/* 11-band acoustic pulse equalizer driven directly by DOM refs */}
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
              <span className="text-xs text-slate-300 shrink-0 max-w-[200px] truncate" aria-live="polite">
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
                    className="pressable px-2.5 py-1 rounded-full bg-amber-500/25 border border-amber-400/40 text-amber-100 text-[11px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
                  >
                    Enviar
                  </button>
                  <button
                    type="button"
                    onClick={discardCallSegment}
                    className="pressable px-2 py-1 rounded-full bg-white/5 border border-white/10 text-slate-300 text-[11px] hover:text-white"
                    title="Descartar audio capturado"
                  >
                    Descartar
                  </button>
                </div>
              )}
            </div>
          ) : (
            <input
              type="text"
              aria-label="Escribe un mensaje para Ian"
              autoComplete="off"
              value={inputText}
              onFocus={() => {
                if (avatarState === "idle") setAvatarState("listening");
              }}
              onBlur={() => {
                if (avatarState === "listening" && !callActive) setAvatarState("idle");
              }}
              onChange={(e) => {
                setInputText(e.target.value);
                if (!callActive && avatarState !== "thinking" && avatarState !== "speaking") {
                  setAvatarState(e.target.value.trim() ? "listening" : "idle");
                }
              }}
              placeholder="Escríbele a Ian o pulsa Llamar para hablar…"
              className="flex-1 bg-transparent text-sm text-slate-100 placeholder-slate-500 px-2 focus:outline-none min-w-0"
            />
          )}

          {avatarState === "speaking" && (
            <button
              type="button"
              onClick={() => stopAudioPlayback(true)}
              aria-label="Cortar voz del agente"
              className="pressable p-2 rounded-full bg-rose-500/20 text-rose-200 border border-rose-400/40 hover:bg-rose-500/30 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400/75"
              title="Cortar voz del agente"
            >
              <VolumeX className="w-4 h-4" aria-hidden="true" />
            </button>
          )}

          {!callActive && (
            <button
              type="submit"
              disabled={!inputText.trim() || avatarState === "thinking"}
              aria-label="Enviar mensaje"
              className="pressable p-2.5 rounded-full bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/35 text-amber-200 disabled:opacity-40 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
              title="Enviar mensaje"
            >
              <Send className="w-4 h-4" aria-hidden="true" />
            </button>
          )}
        </form>
      </footer>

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
          loading={calendarLoading}
          data={calendarData}
          viewMode={calendarView}
          anchorDate={calendarAnchor}
          onChangeView={(v, nextDate) => {
            const targetDate = nextDate || calendarAnchor;
            setCalendarView(v);
            setCalendarAnchor(targetDate);
            fetchCalendar(v, targetDate);
          }}
          onClose={() => setOpenDrawer(null)}
          onRefresh={() => fetchCalendar(calendarView, calendarAnchor)}
          onResolveConfirmation={handleResolveConfirmation}
          onQuickCreateEvent={async (payload) => {
            await fetch("/api/calendar/events", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ ...payload, session_id: WEB_SESSION_ID }),
            });
            await fetchCalendar(calendarView, calendarAnchor);
          }}
          onAskClaudiaDelete={(ev: CalendarEventItem) => {
            setOpenDrawer(null);
            sendTextMessage(`Elimina el evento "${ev.title}" del ${ev.start.slice(0, 10)}`);
          }}
        />

        <NotesDrawer
          open={openDrawer === "notes"}
          loading={notesLoading}
          notesList={notesList}
          notesGraph={notesGraph}
          selectedNote={selectedNote}
          activeFolder={activeFolder}
          onSelectFolder={(f) => {
            setActiveFolder(f);
            setSelectedNote(null);
            selectedNoteRef.current = null;
            fetchNotes(f);
          }}
          onSelectNote={selectNote}
          onRefresh={() => fetchNotes(activeFolder)}
          onClose={() => setOpenDrawer(null)}
        />

        <FinancesDrawer
          open={openDrawer === "finances"}
          loading={financesLoading}
          data={financesData}
          selectedMonth={selectedMonth}
          onChangeMonth={(m) => {
            setSelectedMonth(m);
            fetchFinances(m);
          }}
          onRefresh={() => fetchFinances(selectedMonth)}
          onClose={() => setOpenDrawer(null)}
        />

        <BackendDrawer
          open={openDrawer === "backend"}
          loading={backendLoading}
          data={backendData}
          onRefresh={fetchBackend}
          onClearHistory={handleClearHistory}
          onLearnFromChat={async () => {
            await fetch("/api/memory/learn", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ session_id: WEB_SESSION_ID, limit: 12 }),
            });
            await fetchBackend();
          }}
          onAddPreference={async (payload) => {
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
          }}
          onSupersedePreference={async (id) => {
            await fetch(`/api/memory/preferences/${id}`, { method: "DELETE" });
            await fetchBackend();
          }}
          onAddFact={async (payload) => {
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
          }}
          onInvalidateFact={async (id) => {
            await fetch(`/api/memory/facts/${id}`, { method: "DELETE" });
            await fetchBackend();
          }}
          onClose={() => setOpenDrawer(null)}
        />

        <SettingsDrawer
          open={openDrawer === "settings"}
          settings={runtimeSettings}
          onSave={handleSaveSettings}
          onClose={() => setOpenDrawer(null)}
        />

        <NotificationsDrawer
          open={openDrawer === "notifications"}
          loading={notificationsLoading}
          data={notificationsData}
          onRefresh={fetchNotifications}
          onMarkRead={async (id) => {
            await fetch(`/api/notifications/${id}/read`, { method: "POST" });
            fetchNotifications();
          }}
          onMarkAllRead={async () => {
            await fetch("/api/notifications/read-all", { method: "POST" });
            fetchNotifications();
          }}
          onCompleteReminder={async (id) => {
            await fetch(`/api/reminders/${id}/complete`, { method: "POST" });
            fetchNotifications();
          }}
          onOpenNote={(path) => {
            setOpenDrawer("notes");
            fetchNotes("");
            selectNote(path);
          }}
          onClose={() => setOpenDrawer(null)}
        />

        <AgentInspectorModal
          open={inspectorOpen}
          loading={inspectorLoading}
          agent={inspectedAgent}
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
        />

        <VisualArtifactModal artifact={fullscreenVisual} onClose={() => setFullscreenVisual(null)} />
      </Suspense>
    </div>
  );
}

export default App;
