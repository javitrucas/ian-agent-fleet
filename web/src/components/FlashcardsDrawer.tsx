import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  CalendarCheck,
  Check,
  Flame,
  GraduationCap,
  Layers,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Target,
  Trash2,
  Volume2,
  X,
} from "lucide-react";
import type {
  Flashcard,
  FlashcardAddResponse,
  FlashcardAudioSide,
  FlashcardDeck,
  FlashcardDeckCardsResponse,
  FlashcardDecksResponse,
  FlashcardGrade,
  FlashcardInput,
  FlashcardReviewNext,
  FlashcardReviewResult,
  FlashcardStats,
} from "../types/flashcards";
import { DrawerShell, useReducedMotion } from "./uiMotion";

export interface FlashcardsDrawerProps {
  open: boolean;
  onClose: () => void;
  authToken?: string;
}

type View = "decks" | "review" | "summary" | "deck";

interface SessionTally {
  reviewed: number;
  again: number;
  hard: number;
  good: number;
  easy: number;
  startedAt: number;
}

const GRADES: { grade: FlashcardGrade; label: string; key: string; className: string }[] = [
  { grade: "again", label: "Otra vez", key: "1", className: "bg-rose-500/15 border-rose-400/35 text-rose-200 hover:bg-rose-500/25" },
  { grade: "hard", label: "Difícil", key: "2", className: "bg-amber-500/15 border-amber-400/35 text-amber-200 hover:bg-amber-500/25" },
  { grade: "good", label: "Bien", key: "3", className: "bg-emerald-500/15 border-emerald-400/35 text-emerald-200 hover:bg-emerald-500/25" },
  { grade: "easy", label: "Fácil", key: "4", className: "bg-sky-500/15 border-sky-400/35 text-sky-200 hover:bg-sky-500/25" },
];

const LANGUAGES: { code: string; label: string; flag: string }[] = [
  { code: "fr", label: "Francés", flag: "🇫🇷" },
  { code: "en", label: "Inglés", flag: "🇬🇧" },
  { code: "it", label: "Italiano", flag: "🇮🇹" },
  { code: "de", label: "Alemán", flag: "🇩🇪" },
  { code: "pt", label: "Portugués", flag: "🇵🇹" },
];

const STATE_LABELS: Record<Flashcard["state"], { label: string; className: string }> = {
  new: { label: "Nueva", className: "bg-sky-500/15 text-sky-200 border-sky-400/30" },
  learning: { label: "Aprendiendo", className: "bg-amber-500/15 text-amber-200 border-amber-400/30" },
  relearning: { label: "Reaprendiendo", className: "bg-rose-500/15 text-rose-200 border-rose-400/30" },
  review: { label: "Repaso", className: "bg-emerald-500/15 text-emerald-200 border-emerald-400/30" },
};

const AUTOPLAY_KEY = "ian.flashcards.autoplay";
const EMPTY_FORM: FlashcardInput = { front: "", back: "", example: "", example_translation: "", notes: "" };

function flagFor(lang: string): string {
  return LANGUAGES.find((l) => l.code === lang)?.flag || "🌍";
}

function newTally(): SessionTally {
  return { reviewed: 0, again: 0, hard: 0, good: 0, easy: 0, startedAt: Date.now() };
}

function formatDue(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const diffMin = (d.getTime() - Date.now()) / 60000;
  if (diffMin <= 0) return "pendiente";
  if (diffMin < 60) return `en ${Math.round(diffMin)} min`;
  if (diffMin < 60 * 24) return `en ${Math.round(diffMin / 60)} h`;
  return d.toLocaleDateString("es-ES", { day: "2-digit", month: "short" });
}

export const FlashcardsDrawer: React.FC<FlashcardsDrawerProps> = ({ open, onClose, authToken }) => {
  const reducedMotion = useReducedMotion();
  const [view, setView] = useState<View>("decks");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [decks, setDecks] = useState<FlashcardDeck[]>([]);
  const [stats, setStats] = useState<FlashcardStats | null>(null);

  // Review session
  const [sessionDeckId, setSessionDeckId] = useState<number | null>(null);
  const [current, setCurrent] = useState<FlashcardReviewNext | null>(null);
  const [flipped, setFlipped] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [tally, setTally] = useState<SessionTally>(newTally);
  const [autoPlay, setAutoPlay] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(AUTOPLAY_KEY) === "1";
    } catch {
      return false;
    }
  });
  const [playing, setPlaying] = useState<FlashcardAudioSide | null>(null);
  const shownAtRef = useRef<number>(Date.now());
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlCache = useRef<Map<string, string>>(new Map());

  // Deck browser
  const [deckDetail, setDeckDetail] = useState<FlashcardDeckCardsResponse | null>(null);
  const [editingId, setEditingId] = useState<number | "new" | null>(null);
  const [form, setForm] = useState<FlashcardInput>(EMPTY_FORM);
  const [newDeckName, setNewDeckName] = useState("");
  const [newDeckLang, setNewDeckLang] = useState("fr");
  const [notice, setNotice] = useState<string | null>(null);

  const api = useCallback(
    async <T,>(path: string, init?: RequestInit): Promise<T> => {
      const headers = new Headers(init?.headers);
      if (init?.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
      if (authToken) headers.set("Authorization", `Bearer ${authToken}`);
      const res = await fetch(path, { ...init, headers });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = (data as { detail?: unknown })?.detail;
        throw new Error(typeof detail === "string" ? detail : `Error ${res.status}`);
      }
      return data as T;
    },
    [authToken],
  );

  const loadDecks = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api<FlashcardDecksResponse>("/api/flashcards/decks");
      setDecks(data.decks || []);
      setStats(data.stats || null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudieron cargar los mazos.");
    } finally {
      setLoading(false);
    }
  }, [api]);

  const loadDeck = useCallback(
    async (deckId: number) => {
      setLoading(true);
      setError(null);
      try {
        const data = await api<FlashcardDeckCardsResponse>(`/api/flashcards/decks/${deckId}/cards`);
        setDeckDetail(data);
      } catch (e) {
        setError(e instanceof Error ? e.message : "No se pudo cargar el mazo.");
      } finally {
        setLoading(false);
      }
    },
    [api],
  );

  useEffect(() => {
    if (open) {
      setView("decks");
      loadDecks();
    } else {
      audioRef.current?.pause();
    }
  }, [open, loadDecks]);

  useEffect(() => {
    const cache = audioUrlCache.current;
    return () => {
      audioRef.current?.pause();
      cache.forEach((url) => URL.revokeObjectURL(url));
      cache.clear();
    };
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem(AUTOPLAY_KEY, autoPlay ? "1" : "0");
    } catch {
      /* private mode */
    }
  }, [autoPlay]);

  const playAudio = useCallback(
    async (cardId: number, side: FlashcardAudioSide) => {
      const key = `${cardId}:${side}`;
      try {
        setPlaying(side);
        let url = audioUrlCache.current.get(key);
        if (!url) {
          const headers: HeadersInit = authToken ? { Authorization: `Bearer ${authToken}` } : {};
          const res = await fetch(`/api/flashcards/cards/${cardId}/audio?side=${side}`, { headers });
          if (!res.ok) throw new Error("audio");
          url = URL.createObjectURL(await res.blob());
          audioUrlCache.current.set(key, url);
        }
        audioRef.current?.pause();
        const audio = new Audio(url);
        audioRef.current = audio;
        audio.onended = () => setPlaying(null);
        audio.onerror = () => setPlaying(null);
        await audio.play();
      } catch {
        setPlaying(null);
      }
    },
    [authToken],
  );

  const showCard = useCallback(
    (next: FlashcardReviewNext) => {
      setCurrent(next);
      setFlipped(false);
      shownAtRef.current = Date.now();
      if (!next.card) {
        setView("summary");
        return;
      }
      if (autoPlay) void playAudio(next.card.id, "front");
    },
    [autoPlay, playAudio],
  );

  const startReview = useCallback(
    async (deckId: number | null) => {
      setError(null);
      setSessionDeckId(deckId);
      setTally(newTally());
      setView("review");
      setCurrent(null);
      try {
        const q = deckId != null ? `?deck_id=${deckId}` : "";
        const next = await api<FlashcardReviewNext>(`/api/flashcards/review/next${q}`);
        showCard(next);
      } catch (e) {
        setError(e instanceof Error ? e.message : "No se pudo iniciar el repaso.");
        setView("decks");
      }
    },
    [api, showCard],
  );

  const grade = useCallback(
    async (g: FlashcardGrade) => {
      const card = current?.card;
      if (!card || !flipped || submitting) return;
      setSubmitting(true);
      try {
        const res = await api<FlashcardReviewResult>("/api/flashcards/review", {
          method: "POST",
          body: JSON.stringify({
            card_id: card.id,
            grade: g,
            response_ms: Math.max(0, Date.now() - shownAtRef.current),
            deck_id: sessionDeckId,
          }),
        });
        setTally((t) => ({ ...t, reviewed: t.reviewed + 1, [g]: t[g] + 1 }));
        showCard(res.next);
      } catch (e) {
        setError(e instanceof Error ? e.message : "No se pudo guardar la respuesta.");
      } finally {
        setSubmitting(false);
      }
    },
    [api, current, flipped, sessionDeckId, showCard, submitting],
  );

  // Keyboard shortcuts in review mode: Space/Enter flip, 1–4 grade.
  useEffect(() => {
    if (!open || view !== "review") return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === " " || e.key === "Enter") {
        // Let focused buttons/links handle their own activation.
        if (target && (target.tagName === "BUTTON" || target.tagName === "A" || target.tagName === "SELECT")) return;
        if (!current?.card || flipped) return;
        e.preventDefault();
        setFlipped(true);
        return;
      }
      const match = GRADES.find((x) => x.key === e.key);
      if (match && flipped) {
        e.preventDefault();
        void grade(match.grade);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, view, current, flipped, grade]);

  const createDeck = async () => {
    const name = newDeckName.trim();
    if (!name) return;
    try {
      await api("/api/flashcards/decks", { method: "POST", body: JSON.stringify({ name, language: newDeckLang }) });
      setNewDeckName("");
      await loadDecks();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo crear el mazo.");
    }
  };

  const openDeck = async (deckId: number) => {
    setEditingId(null);
    setNotice(null);
    setView("deck");
    await loadDeck(deckId);
  };

  const saveCard = async () => {
    if (!deckDetail || !form.front.trim() || !form.back.trim()) return;
    setNotice(null);
    try {
      if (editingId === "new") {
        const res = await api<FlashcardAddResponse>(`/api/flashcards/decks/${deckDetail.deck.id}/cards`, {
          method: "POST",
          body: JSON.stringify({ cards: [form] }),
        });
        if (res.duplicates.length) setNotice(`Ya existía «${res.duplicates[0].front}» en este mazo.`);
      } else if (typeof editingId === "number") {
        await api(`/api/flashcards/cards/${editingId}`, { method: "PATCH", body: JSON.stringify(form) });
      }
      setEditingId(null);
      setForm(EMPTY_FORM);
      await loadDeck(deckDetail.deck.id);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "No se pudo guardar la tarjeta.");
    }
  };

  const toggleSuspend = async (card: Flashcard) => {
    if (!deckDetail) return;
    await api(`/api/flashcards/cards/${card.id}`, { method: "PATCH", body: JSON.stringify({ suspended: !card.suspended }) }).catch(
      () => undefined,
    );
    await loadDeck(deckDetail.deck.id);
  };

  const deleteCard = async (card: Flashcard) => {
    if (!deckDetail) return;
    if (!window.confirm(`¿Borrar la tarjeta «${card.front}»?`)) return;
    await api(`/api/flashcards/cards/${card.id}`, { method: "DELETE" }).catch(() => undefined);
    await loadDeck(deckDetail.deck.id);
  };

  const backToDecks = () => {
    audioRef.current?.pause();
    setView("decks");
    setDeckDetail(null);
    void loadDecks();
  };

  const totalDue = stats?.due_today ?? 0;
  const progress = useMemo(() => {
    const remaining = current?.remaining?.total ?? 0;
    const total = tally.reviewed + remaining;
    return total ? Math.round((tally.reviewed / total) * 100) : 0;
  }, [current, tally.reviewed]);

  const deckLang = current?.deck?.language || "fr";
  const nativeLang = current?.deck?.native_language || "es";
  const flipTransition = reducedMotion ? "none" : "transform 480ms cubic-bezier(0.2, 0.7, 0.2, 1)";

  // ------------------------------------------------------------------ renderers
  const renderStatsRow = (s: FlashcardStats | null) => (
    <div className="grid grid-cols-3 gap-2">
      <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3">
        <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
          <CalendarCheck className="w-3.5 h-3.5 text-sky-300" /> Hoy
        </div>
        <div className="text-lg font-semibold text-white tabular-nums">{s?.due_today ?? 0}</div>
        <div className="text-[10px] text-slate-500">{s?.reviewed_today ?? 0} repasadas</div>
      </div>
      <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3">
        <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
          <Flame className="w-3.5 h-3.5 text-orange-300" /> Racha
        </div>
        <div className="text-lg font-semibold text-white tabular-nums">{s?.streak_days ?? 0} d</div>
        <div className="text-[10px] text-slate-500">{s?.studied_today ? "hoy ✓" : "aún no hoy"}</div>
      </div>
      <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3">
        <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
          <Target className="w-3.5 h-3.5 text-emerald-300" /> Retención
        </div>
        <div className="text-lg font-semibold text-white tabular-nums">
          {s?.retention_30d == null ? "—" : `${Math.round(s.retention_30d * 100)}%`}
        </div>
        <div className="text-[10px] text-slate-500">30 días</div>
      </div>
    </div>
  );

  const renderDecks = () => (
    <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-4">
      {renderStatsRow(stats)}

      {totalDue > 0 && (
        <button
          type="button"
          onClick={() => startReview(null)}
          className="pressable w-full min-h-12 rounded-xl bg-violet-500/25 hover:bg-violet-500/35 border border-violet-400/40 text-violet-50 text-sm font-medium flex items-center justify-center gap-2"
        >
          <Play className="w-4 h-4" /> Repasar todo ({totalDue})
        </button>
      )}

      {decks.length === 0 && !loading ? (
        <div className="rounded-xl bg-white/[0.02] border border-white/10 p-6 text-center space-y-1.5">
          <p className="text-sm text-slate-200">Aún no tienes mazos.</p>
          <p className="text-xs text-slate-400">
            Pídele a Mr. Che en el chat: «hazme flashcards de la comida en francés», o crea uno aquí abajo.
          </p>
        </div>
      ) : (
        <ul className="space-y-2.5">
          {decks.map((deck) => {
            const c = deck.counts;
            const due = (c?.due_today ?? 0) + Math.min(c?.new ?? 0, stats?.new_available_today ?? 0);
            return (
              <li key={deck.id} className="rounded-xl bg-white/[0.03] border border-white/10 p-3.5 flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => openDeck(deck.id)}
                  className="flex-1 min-w-0 text-left"
                  aria-label={`Ver tarjetas de ${deck.name}`}
                >
                  <div className="flex items-center gap-2">
                    <span aria-hidden="true">{flagFor(deck.language)}</span>
                    <span className="text-sm font-medium text-white truncate">{deck.name}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-slate-400">
                    <span className="text-emerald-300">{c?.due_today ?? 0} pendientes</span>
                    <span className="text-sky-300">{c?.new ?? 0} nuevas</span>
                    <span>{c?.total ?? 0} total</span>
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => startReview(deck.id)}
                  disabled={due === 0}
                  className="pressable shrink-0 min-h-11 px-4 rounded-xl bg-violet-500/20 hover:bg-violet-500/30 border border-violet-400/35 text-violet-100 text-xs font-medium disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  Repasar
                </button>
              </li>
            );
          })}
        </ul>
      )}

      <form
        className="rounded-xl bg-white/[0.02] border border-dashed border-white/15 p-3 flex flex-col sm:flex-row gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void createDeck();
        }}
      >
        <input
          value={newDeckName}
          onChange={(e) => setNewDeckName(e.target.value)}
          placeholder="Nuevo mazo (ej. Francés - Viajes)"
          className="flex-1 min-h-11 rounded-lg bg-black/20 border border-white/10 px-3 text-sm text-white placeholder:text-slate-500"
          aria-label="Nombre del nuevo mazo"
        />
        <div className="flex gap-2">
          <select
            value={newDeckLang}
            onChange={(e) => setNewDeckLang(e.target.value)}
            className="min-h-11 rounded-lg bg-black/20 border border-white/10 px-2 text-sm text-white"
            aria-label="Idioma del mazo"
          >
            {LANGUAGES.map((l) => (
              <option key={l.code} value={l.code}>
                {l.flag} {l.label}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={!newDeckName.trim()}
            className="pressable min-h-11 px-3 rounded-lg bg-white/10 hover:bg-white/15 border border-white/15 text-sm text-white flex items-center gap-1.5 disabled:opacity-40"
          >
            <Plus className="w-4 h-4" /> Crear
          </button>
        </div>
      </form>
    </div>
  );

  const renderReview = () => {
    const card = current?.card;
    const intervals = current?.intervals || {};
    return (
      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 flex flex-col gap-4">
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>
              {tally.reviewed} repasadas · quedan {current?.remaining?.total ?? "…"}
            </span>
            <label className="flex items-center gap-1.5 cursor-pointer select-none">
              <input type="checkbox" checked={autoPlay} onChange={(e) => setAutoPlay(e.target.checked)} className="accent-violet-400" />
              Auto-reproducir
            </label>
          </div>
          <div
            className="h-1.5 rounded-full bg-white/10 overflow-hidden"
            role="progressbar"
            aria-valuenow={progress}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Progreso de la sesión"
          >
            <div
              className="h-full bg-violet-400 rounded-full"
              style={{ width: `${progress}%`, transition: reducedMotion ? "none" : "width 300ms ease" }}
            />
          </div>
        </div>

        {!card ? (
          <div className="flex-1 flex items-center justify-center text-sm text-slate-400">Cargando…</div>
        ) : (
          <>
            <div style={{ perspective: "1200px" }} className="w-full">
              <div
                role="button"
                tabIndex={0}
                aria-label={flipped ? "Tarjeta: respuesta visible" : "Tarjeta: pulsa para ver la respuesta"}
                onClick={() => setFlipped(true)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    e.stopPropagation();
                    setFlipped(true);
                  }
                }}
                className="relative w-full min-h-[300px] sm:min-h-[340px] cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/60 rounded-2xl"
                style={{
                  transformStyle: "preserve-3d",
                  transition: flipTransition,
                  transform: flipped && !reducedMotion ? "rotateY(180deg)" : "none",
                }}
              >
                {/* Front */}
                <div
                  className="absolute inset-0 rounded-2xl border border-white/12 bg-gradient-to-br from-violet-500/15 via-white/[0.04] to-sky-500/10 p-6 flex flex-col items-center justify-center text-center gap-4"
                  style={{
                    backfaceVisibility: "hidden",
                    WebkitBackfaceVisibility: "hidden",
                    visibility: reducedMotion && flipped ? "hidden" : "visible",
                  }}
                  aria-hidden={flipped}
                >
                  <span className="absolute top-3 left-4 text-[11px] text-slate-400">
                    {flagFor(deckLang)} {current?.deck?.name}
                  </span>
                  <span className={`absolute top-3 right-4 text-[10px] px-2 py-0.5 rounded-full border ${STATE_LABELS[card.state].className}`}>
                    {STATE_LABELS[card.state].label}
                  </span>
                  <p lang={deckLang} className="text-3xl sm:text-4xl font-semibold text-white leading-tight break-words">
                    {card.front}
                  </p>
                  <p className="text-xs text-slate-500">Espacio o toca para girar</p>
                </div>

                {/* Back */}
                <div
                  className="absolute inset-0 rounded-2xl border border-white/12 bg-gradient-to-br from-emerald-500/10 via-white/[0.04] to-violet-500/10 p-6 flex flex-col justify-center gap-3 overflow-y-auto"
                  style={{
                    backfaceVisibility: "hidden",
                    WebkitBackfaceVisibility: "hidden",
                    transform: reducedMotion ? "none" : "rotateY(180deg)",
                    visibility: reducedMotion && !flipped ? "hidden" : "visible",
                  }}
                  aria-hidden={!flipped}
                >
                  <p lang={deckLang} className="text-xl font-semibold text-white text-center break-words">
                    {card.front}
                  </p>
                  <p lang={nativeLang} className="text-2xl text-emerald-200 text-center break-words">
                    {card.back}
                  </p>
                  {card.example && (
                    <div className="rounded-xl bg-black/20 border border-white/10 p-3 text-sm">
                      <p lang={deckLang} className="text-slate-100 italic">
                        {card.example}
                      </p>
                      {card.example_translation && (
                        <p lang={nativeLang} className="text-slate-400 text-xs mt-1">
                          {card.example_translation}
                        </p>
                      )}
                    </div>
                  )}
                  {card.notes && <p className="text-xs text-amber-200/90 whitespace-pre-line">📝 {card.notes}</p>}
                </div>
              </div>
            </div>

            <div className="flex items-center justify-center gap-2">
              <button
                type="button"
                onClick={() => playAudio(card.id, "front")}
                className="pressable min-h-11 px-4 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-sm text-slate-200 flex items-center gap-2"
                aria-label="Escuchar pronunciación"
              >
                <Volume2 className={`w-4 h-4 ${playing === "front" ? "text-violet-300" : ""}`} /> Pronunciar
              </button>
              {flipped && card.example && (
                <button
                  type="button"
                  onClick={() => playAudio(card.id, "example")}
                  className="pressable min-h-11 px-4 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-sm text-slate-200 flex items-center gap-2"
                  aria-label="Escuchar el ejemplo"
                >
                  <Volume2 className={`w-4 h-4 ${playing === "example" ? "text-violet-300" : ""}`} /> Ejemplo
                </button>
              )}
            </div>

            {flipped ? (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {GRADES.map((g) => (
                  <button
                    key={g.grade}
                    type="button"
                    disabled={submitting}
                    onClick={() => grade(g.grade)}
                    className={`pressable min-h-14 rounded-xl border px-2 py-2 flex flex-col items-center justify-center gap-0.5 disabled:opacity-50 ${g.className}`}
                  >
                    <span className="text-sm font-medium">{g.label}</span>
                    <span className="text-[11px] opacity-80 tabular-nums">
                      {intervals[g.grade] || ""} <kbd className="hidden sm:inline opacity-60 ml-1">{g.key}</kbd>
                    </span>
                  </button>
                ))}
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setFlipped(true)}
                className="pressable min-h-14 w-full rounded-xl bg-violet-500/25 hover:bg-violet-500/35 border border-violet-400/40 text-violet-50 text-sm font-medium"
              >
                Mostrar respuesta <kbd className="hidden sm:inline opacity-60 ml-1">Espacio</kbd>
              </button>
            )}

            <button
              type="button"
              onClick={() => setView("summary")}
              className="self-center text-xs text-slate-400 hover:text-white underline-offset-2 hover:underline min-h-11 px-3"
            >
              Terminar sesión
            </button>
          </>
        )}
      </div>
    );
  };

  const renderSummary = () => {
    const correct = tally.reviewed - tally.again;
    const pct = tally.reviewed ? Math.round((correct / tally.reviewed) * 100) : null;
    const minutes = Math.max(1, Math.round((Date.now() - tally.startedAt) / 60000));
    const remaining = current?.remaining?.total ?? 0;
    return (
      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-6 space-y-5">
        <div className="text-center space-y-1">
          <div className="text-4xl" aria-hidden="true">
            {tally.reviewed === 0 ? "🎉" : pct != null && pct >= 80 ? "🏆" : "💪"}
          </div>
          <h3 className="text-lg font-medium text-white">
            {tally.reviewed === 0 ? "¡Nada pendiente por ahora!" : "Sesión terminada"}
          </h3>
          <p className="text-xs text-slate-400" lang="fr">
            {tally.reviewed === 0 ? "Reviens plus tard !" : "Bravo, continue comme ça !"}
          </p>
        </div>
        {tally.reviewed > 0 && (
          <div className="grid grid-cols-3 gap-2 text-center">
            <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3">
              <div className="text-lg font-semibold text-white tabular-nums">{tally.reviewed}</div>
              <div className="text-[11px] text-slate-400">tarjetas</div>
            </div>
            <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3">
              <div className="text-lg font-semibold text-white tabular-nums">{pct}%</div>
              <div className="text-[11px] text-slate-400">aciertos</div>
            </div>
            <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3">
              <div className="text-lg font-semibold text-white tabular-nums">{minutes} min</div>
              <div className="text-[11px] text-slate-400">tiempo</div>
            </div>
          </div>
        )}
        {tally.reviewed > 0 && (
          <div className="flex justify-center gap-3 text-[11px] text-slate-400">
            <span className="text-rose-300">{tally.again} otra vez</span>
            <span className="text-amber-300">{tally.hard} difícil</span>
            <span className="text-emerald-300">{tally.good} bien</span>
            <span className="text-sky-300">{tally.easy} fácil</span>
          </div>
        )}
        <div className="flex flex-col sm:flex-row gap-2">
          {remaining > 0 && (
            <button
              type="button"
              onClick={() => startReview(sessionDeckId)}
              className="pressable flex-1 min-h-12 rounded-xl bg-violet-500/25 hover:bg-violet-500/35 border border-violet-400/40 text-violet-50 text-sm font-medium"
            >
              Seguir repasando ({remaining})
            </button>
          )}
          <button
            type="button"
            onClick={backToDecks}
            className="pressable flex-1 min-h-12 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-slate-200 text-sm"
          >
            Volver a los mazos
          </button>
        </div>
      </div>
    );
  };

  const renderCardForm = () => {
    const lang = deckDetail?.deck.language || "fr";
    const field = (key: keyof FlashcardInput, label: string, opts: { lang?: string; multiline?: boolean; required?: boolean } = {}) => {
      const value = (form[key] as string) || "";
      const onChange = (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
        setForm((f) => ({ ...f, [key]: e.target.value }));
      const cls = "w-full rounded-lg bg-black/20 border border-white/10 px-3 py-2 text-sm text-white placeholder:text-slate-500";
      return opts.multiline ? (
        <textarea rows={2} value={value} onChange={onChange} lang={opts.lang} aria-label={label} placeholder={label} className={cls} />
      ) : (
        <input
          value={value}
          onChange={onChange}
          lang={opts.lang}
          aria-label={label}
          placeholder={label}
          required={opts.required}
          className={`${cls} min-h-11`}
        />
      );
    };
    return (
      <form
        className="rounded-xl bg-white/[0.04] border border-violet-400/25 p-3 space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          void saveCard();
        }}
      >
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {field("front", `Anverso (${lang})`, { lang, required: true })}
          {field("back", "Reverso (español)", { lang: "es", required: true })}
        </div>
        {field("example", "Ejemplo", { lang })}
        {field("example_translation", "Traducción del ejemplo", { lang: "es" })}
        {field("notes", "Notas (género, pronunciación, IPA…)", { multiline: true })}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => {
              setEditingId(null);
              setForm(EMPTY_FORM);
            }}
            className="pressable min-h-11 px-3 rounded-lg text-sm text-slate-300 hover:bg-white/5"
          >
            Cancelar
          </button>
          <button
            type="submit"
            disabled={!form.front.trim() || !form.back.trim()}
            className="pressable min-h-11 px-4 rounded-lg bg-violet-500/30 hover:bg-violet-500/40 border border-violet-400/40 text-sm text-white flex items-center gap-1.5 disabled:opacity-40"
          >
            <Check className="w-4 h-4" /> Guardar
          </button>
        </div>
      </form>
    );
  };

  const renderDeck = () => {
    if (!deckDetail) {
      return <div className="flex-1 flex items-center justify-center text-sm text-slate-400">Cargando…</div>;
    }
    const { deck, cards } = deckDetail;
    return (
      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <h3 className="text-sm font-medium text-white truncate">
              {flagFor(deck.language)} {deck.name}
            </h3>
            {deck.description && <p className="text-xs text-slate-400">{deck.description}</p>}
          </div>
          <div className="flex gap-2 shrink-0">
            <button
              type="button"
              onClick={() => {
                setEditingId("new");
                setForm(EMPTY_FORM);
              }}
              className="pressable min-h-11 px-3 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-xs text-slate-200 flex items-center gap-1.5"
            >
              <Plus className="w-4 h-4" /> Tarjeta
            </button>
            <button
              type="button"
              onClick={() => startReview(deck.id)}
              className="pressable min-h-11 px-4 rounded-xl bg-violet-500/25 hover:bg-violet-500/35 border border-violet-400/40 text-violet-50 text-xs font-medium"
            >
              Repasar
            </button>
          </div>
        </div>

        {renderStatsRow(deckDetail.stats)}
        {notice && <p className="text-xs text-amber-200">{notice}</p>}
        {editingId === "new" && renderCardForm()}

        {cards.length === 0 ? (
          <p className="text-sm text-slate-400 text-center py-6">Este mazo está vacío.</p>
        ) : (
          <ul className="space-y-2">
            {cards.map((card) =>
              editingId === card.id ? (
                <li key={card.id}>{renderCardForm()}</li>
              ) : (
                <li
                  key={card.id}
                  className={`rounded-xl border border-white/10 bg-white/[0.03] p-3 flex items-start gap-3 ${card.suspended ? "opacity-50" : ""}`}
                >
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-baseline gap-x-2">
                      <span lang={deck.language} className="text-sm font-medium text-white">
                        {card.front}
                      </span>
                      <span lang={deck.native_language} className="text-sm text-slate-300">
                        — {card.back}
                      </span>
                    </div>
                    {card.example && (
                      <p lang={deck.language} className="text-xs text-slate-400 italic mt-0.5 truncate">
                        {card.example}
                      </p>
                    )}
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-[10px] text-slate-500">
                      <span className={`px-1.5 py-0.5 rounded-full border ${STATE_LABELS[card.state].className}`}>
                        {STATE_LABELS[card.state].label}
                      </span>
                      {card.state !== "new" && <span>{formatDue(card.due_at)}</span>}
                      {card.suspended && <span>suspendida</span>}
                    </div>
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <button
                      type="button"
                      onClick={() => playAudio(card.id, "front")}
                      className="pressable w-11 h-11 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 flex items-center justify-center"
                      aria-label={`Pronunciar ${card.front}`}
                    >
                      <Volume2 className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingId(card.id);
                        setForm({
                          front: card.front,
                          back: card.back,
                          example: card.example,
                          example_translation: card.example_translation,
                          notes: card.notes,
                        });
                      }}
                      className="pressable w-11 h-11 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 flex items-center justify-center"
                      aria-label={`Editar ${card.front}`}
                    >
                      <Pencil className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleSuspend(card)}
                      className="pressable hidden sm:flex w-11 h-11 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 items-center justify-center text-[10px]"
                      aria-label={card.suspended ? `Reactivar ${card.front}` : `Suspender ${card.front}`}
                      title={card.suspended ? "Reactivar" : "Suspender"}
                    >
                      {card.suspended ? "▶" : "❚❚"}
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteCard(card)}
                      className="pressable w-11 h-11 rounded-lg text-slate-400 hover:text-rose-300 hover:bg-rose-500/10 flex items-center justify-center"
                      aria-label={`Borrar ${card.front}`}
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </li>
              ),
            )}
          </ul>
        )}
      </div>
    );
  };

  const subtitle =
    view === "review"
      ? current?.deck?.name || "Sesión de repaso"
      : view === "deck"
        ? `${deckDetail?.cards.length ?? 0} tarjetas`
        : `Mr. Che · ${totalDue} pendientes hoy`;

  return (
    <DrawerShell open={open} onClose={onClose} labelledBy="flashcards-drawer-title" maxWidthClass="max-w-2xl">
      <div className="flex items-center justify-between px-4 sm:px-6 py-4 border-b border-white/10">
        <div className="flex items-center gap-3 min-w-0">
          {view !== "decks" ? (
            <button
              type="button"
              onClick={backToDecks}
              className="pressable w-10 h-10 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 flex items-center justify-center text-slate-300"
              aria-label="Volver a los mazos"
            >
              <ArrowLeft className="w-4 h-4" />
            </button>
          ) : (
            <div className="w-10 h-10 rounded-xl bg-violet-500/15 border border-violet-400/25 flex items-center justify-center text-violet-300">
              <GraduationCap className="w-5 h-5" />
            </div>
          )}
          <div className="min-w-0">
            <h2 id="flashcards-drawer-title" className="text-base font-medium text-white tracking-tight flex items-center gap-1.5">
              <Layers className="w-4 h-4 text-violet-300" /> Flashcards
            </h2>
            <p className="text-xs text-slate-400 truncate">{subtitle}</p>
          </div>
        </div>
        <div className="flex items-center gap-1">
          {(view === "decks" || view === "deck") && (
            <button
              type="button"
              onClick={() => (view === "deck" && deckDetail ? loadDeck(deckDetail.deck.id) : loadDecks())}
              disabled={loading}
              className="pressable p-2.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition-colors disabled:opacity-40"
              aria-label="Actualizar flashcards"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="pressable p-2.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition-colors"
            aria-label="Cerrar panel de flashcards"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {error && (
        <div className="mx-4 sm:mx-6 mt-3 rounded-lg bg-rose-500/10 border border-rose-400/30 px-3 py-2 text-xs text-rose-200">{error}</div>
      )}

      {view === "decks" && renderDecks()}
      {view === "review" && renderReview()}
      {view === "summary" && renderSummary()}
      {view === "deck" && renderDeck()}
    </DrawerShell>
  );
};

export default FlashcardsDrawer;
