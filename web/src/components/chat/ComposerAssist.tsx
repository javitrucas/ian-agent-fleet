import React, { useEffect, useMemo, useState } from "react";
import { Eraser, ListTodo, MessageSquarePlus, Search, Sunrise, Wallet } from "lucide-react";
import { MENTIONABLE_AGENTS, fold, mentionHandle, type RoleProfileLite } from "./agentMeta";

export type ChatCommandId = "briefing" | "gasto" | "pendientes" | "nueva" | "limpiar" | "buscar";

export interface ChatCommand {
  id: ChatCommandId;
  label: string;
  hint: string;
  icon: React.ElementType;
}

export const CHAT_COMMANDS: ChatCommand[] = [
  { id: "briefing", label: "/briefing", hint: "Lanza ahora el briefing matutino", icon: Sunrise },
  { id: "gasto", label: "/gasto", hint: "Apunta un gasto (Jaime)", icon: Wallet },
  { id: "pendientes", label: "/pendientes", hint: "Qué tengo pendiente hoy", icon: ListTodo },
  { id: "nueva", label: "/nueva", hint: "Nueva conversación", icon: MessageSquarePlus },
  { id: "buscar", label: "/buscar", hint: "Buscar en el historial", icon: Search },
  { id: "limpiar", label: "/limpiar", hint: "Vaciar esta conversación", icon: Eraser },
];

type AssistItem =
  | { type: "agent"; key: string; agent: RoleProfileLite }
  | { type: "command"; key: string; command: ChatCommand };

/** Matches a command typed as the whole message, e.g. "/briefing" or "/gasto 12€ café". */
export function parseCommand(text: string): { id: ChatCommandId; rest: string } | null {
  const m = /^\/([a-záéíóúñ]+)\b\s*(.*)$/is.exec(text.trim());
  if (!m) return null;
  const cmd = CHAT_COMMANDS.find((c) => c.id === fold(m[1]));
  return cmd ? { id: cmd.id, rest: m[2].trim() } : null;
}

interface UseComposerAssistArgs {
  text: string;
  setText: (v: string) => void;
  onCommand: (id: ChatCommandId, rest: string) => void;
}

export function useComposerAssist({ text, setText, onCommand }: UseComposerAssistArgs) {
  const [active, setActive] = useState(0);
  const [dismissedFor, setDismissedFor] = useState<string | null>(null);

  const items: AssistItem[] = useMemo(() => {
    if (dismissedFor === text) return [];
    const mention = /^@([\p{L}.]*)$/u.exec(text);
    if (mention) {
      const q = fold(mention[1]).replace(/[^a-z]/g, "");
      return MENTIONABLE_AGENTS.filter(
        (a) => !q || fold(a.name).replace(/[^a-z]/g, "").startsWith(q) || fold(a.profession).includes(q),
      ).map((agent) => ({ type: "agent" as const, key: agent.id, agent }));
    }
    const cmd = /^\/(\p{L}*)$/u.exec(text);
    if (cmd) {
      const q = fold(cmd[1]);
      return CHAT_COMMANDS.filter((c) => c.id.startsWith(q)).map((command) => ({
        type: "command" as const,
        key: command.id,
        command,
      }));
    }
    return [];
  }, [text, dismissedFor]);

  useEffect(() => {
    setActive(0);
  }, [items.length, text]);

  const pick = (item: AssistItem) => {
    if (item.type === "agent") {
      setText(`@${mentionHandle(item.agent.name)} `);
    } else {
      setText("");
      onCommand(item.command.id, "");
    }
  };

  /** Returns true when the key was consumed by the menu. */
  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>): boolean => {
    if (!items.length) return false;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => (i + 1) % items.length);
      return true;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => (i - 1 + items.length) % items.length);
      return true;
    }
    if (e.key === "Enter" || e.key === "Tab") {
      e.preventDefault();
      pick(items[Math.min(active, items.length - 1)]);
      return true;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      setDismissedFor(text);
      return true;
    }
    return false;
  };

  return { items, active, setActive, pick, onKeyDown, open: items.length > 0 };
}

type Assist = ReturnType<typeof useComposerAssist>;

export const ComposerAssistMenu: React.FC<{ assist: Assist }> = ({ assist }) => {
  if (!assist.open) return null;
  const isAgents = assist.items[0]?.type === "agent";
  return (
    <div
      role="listbox"
      aria-label={isAgents ? "Elegir especialista" : "Comandos"}
      className="dropdown-panel absolute left-2 right-2 sm:right-auto sm:w-80 bottom-full mb-2 glass-dropdown rounded-2xl p-1.5 shadow-2xl z-30 border border-white/10 max-h-72 overflow-y-auto"
    >
      <p className="px-2 pt-1 pb-1.5 text-[10px] uppercase tracking-wider text-slate-500">
        {isAgents ? "Hablar directamente con…" : "Comandos rápidos"}
      </p>
      {assist.items.map((item, idx) => {
        const selected = idx === assist.active;
        return (
          <button
            key={item.key}
            type="button"
            role="option"
            aria-selected={selected}
            onMouseEnter={() => assist.setActive(idx)}
            onMouseDown={(e) => {
              e.preventDefault(); // keep focus in the composer
              assist.pick(item);
            }}
            className={`w-full flex items-center gap-2.5 px-2.5 py-1.5 rounded-xl text-left ${
              selected ? "bg-amber-500/15 border border-amber-400/30" : "border border-transparent hover:bg-white/[0.05]"
            }`}
          >
            {item.type === "agent" ? (
              <>
                <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: item.agent.color }} />
                <span className="text-xs text-slate-100 font-medium">{item.agent.name}</span>
                <span className="text-[11px] text-slate-400 truncate">{item.agent.profession}</span>
              </>
            ) : (
              <>
                <item.command.icon className="w-3.5 h-3.5 text-amber-300 shrink-0" aria-hidden="true" />
                <span className="text-xs text-slate-100 font-mono">{item.command.label}</span>
                <span className="text-[11px] text-slate-400 truncate">{item.command.hint}</span>
              </>
            )}
          </button>
        );
      })}
    </div>
  );
};
