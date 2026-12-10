import React, { Suspense, lazy, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckSquare,
  ChevronRight,
  Copy,
  Info,
  Lightbulb,
  Sparkles,
} from "lucide-react";

const MermaidArtifact = lazy(() => import("./artifacts/MermaidArtifact"));

type CalloutKind = "summary" | "note" | "todo" | "warning" | "tip" | "important";

interface CalloutSegment {
  kind: "callout";
  calloutType: CalloutKind;
  title: string;
  collapsible: boolean;
  defaultOpen: boolean;
  body: string;
}

interface MarkdownSegment {
  kind: "markdown";
  content: string;
}

type ContentSegment = CalloutSegment | MarkdownSegment;

const CALLOUT_STYLES: Record<
  CalloutKind,
  { border: string; bg: string; titleColor: string; label: string; Icon: React.FC<{ className?: string }> }
> = {
  summary: {
    border: "border-amber-400/35",
    bg: "bg-amber-500/[0.07]",
    titleColor: "text-amber-200",
    label: "Resumen",
    Icon: BookOpen,
  },
  note: {
    border: "border-sky-400/30",
    bg: "bg-sky-500/[0.06]",
    titleColor: "text-sky-200",
    label: "Nota",
    Icon: Info,
  },
  todo: {
    border: "border-emerald-400/30",
    bg: "bg-emerald-500/[0.06]",
    titleColor: "text-emerald-200",
    label: "Tareas",
    Icon: CheckSquare,
  },
  warning: {
    border: "border-rose-400/35",
    bg: "bg-rose-500/[0.08]",
    titleColor: "text-rose-200",
    label: "Aviso",
    Icon: AlertTriangle,
  },
  tip: {
    border: "border-emerald-400/30",
    bg: "bg-emerald-500/[0.06]",
    titleColor: "text-emerald-200",
    label: "Consejo",
    Icon: Lightbulb,
  },
  important: {
    border: "border-amber-400/35",
    bg: "bg-amber-500/[0.08]",
    titleColor: "text-amber-200",
    label: "Importante",
    Icon: Sparkles,
  },
};

const CALLOUT_HEADER_RE =
  /^>\s*\[!(summary|note|todo|warning|tip|important)\]([+-])?(?:\s+(.*))?$/i;

function splitObsidianCallouts(markdown: string): ContentSegment[] {
  const lines = (markdown || "").split(/\r?\n/);
  const segments: ContentSegment[] = [];
  let mdBuffer: string[] = [];
  let inFence = false;

  const flushMd = () => {
    if (mdBuffer.length > 0) {
      segments.push({ kind: "markdown", content: mdBuffer.join("\n") });
      mdBuffer = [];
    }
  };

  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      inFence = !inFence;
      mdBuffer.push(line);
      i++;
      continue;
    }

    if (!inFence) {
      const m = CALLOUT_HEADER_RE.exec(line.trim());
      if (m) {
        flushMd();
        const calloutType = m[1].toLowerCase() as CalloutKind;
        const fold = m[2] || "";
        const customTitle = (m[3] || "").trim();
        const bodyLines: string[] = [];
        i++;
        while (i < lines.length && lines[i].trimStart().startsWith(">")) {
          bodyLines.push(lines[i].replace(/^\s*>\s?/, ""));
          i++;
        }
        segments.push({
          kind: "callout",
          calloutType,
          title: customTitle || CALLOUT_STYLES[calloutType].label,
          collapsible: fold === "-" || fold === "+",
          defaultOpen: fold !== "-",
          body: bodyLines.join("\n").trim(),
        });
        continue;
      }
    }

    mdBuffer.push(line);
    i++;
  }
  flushMd();
  return segments;
}

const CodeBlockWithCopy: React.FC<{ code: string; language: string }> = ({ code, language }) => {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    navigator.clipboard?.writeText(code).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    });
  };

  return (
    <div className="my-2.5 rounded-xl overflow-hidden border border-white/10 bg-black/30">
      <div className="px-3 py-1.5 border-b border-white/8 flex items-center justify-between text-[10.5px] text-slate-400 bg-white/[0.02]">
        <span className="font-mono uppercase tracking-wider">{language || "código"}</span>
        <button
          type="button"
          onClick={handleCopy}
          aria-label="Copiar bloque de código"
          className="pressable inline-flex items-center gap-1 px-1.5 py-0.5 rounded hover:bg-white/10 text-slate-300 hover:text-white"
        >
          {copied ? <Check className="w-3 h-3 text-emerald-300" aria-hidden="true" /> : <Copy className="w-3 h-3" aria-hidden="true" />}
          {copied ? "Copiado" : "Copiar"}
        </button>
      </div>
      <pre className="p-3 overflow-x-auto text-xs leading-relaxed font-mono text-slate-200 m-0">
        <code>{code}</code>
      </pre>
    </div>
  );
};

const MarkdownSegmentView: React.FC<{ content: string }> = ({ content }) => (
  <ReactMarkdown
    remarkPlugins={[remarkGfm]}
    components={{
      a: ({ href, children }) => (
        <a href={href} target="_blank" rel="noopener noreferrer">
          {children}
        </a>
      ),
      table: ({ children }) => (
        <div className="my-3 overflow-x-auto rounded-xl border border-white/10 bg-white/[0.015]">
          <table className="w-full border-collapse text-xs">{children}</table>
        </div>
      ),
      th: ({ children }) => (
        <th className="px-3 py-2 text-left font-semibold text-amber-200 bg-white/[0.04] border-b border-white/10">
          {children}
        </th>
      ),
      td: ({ children }) => (
        <td className="px-3 py-2 border-b border-white/[0.06] font-mono-tabular align-top">
          {children}
        </td>
      ),
      pre: ({ children }) => <>{children}</>,
      code: ({ className, children, ...props }) => {
        const match = /language-([a-zA-Z0-9_-]+)/.exec(className || "");
        const lang = (match?.[1] || "").toLowerCase();
        const raw = String(children ?? "").replace(/\n$/, "");
        const isBlock = Boolean(match) || raw.includes("\n");

        if (isBlock && lang === "mermaid") {
          return (
            <div className="my-3 rounded-xl border border-white/10 bg-[var(--artifact-canvas)] overflow-hidden">
              <Suspense
                fallback={
                  <div className="p-4 text-xs text-slate-400">Renderizando diagrama Mermaid...</div>
                }
              >
                <MermaidArtifact code={raw} />
              </Suspense>
            </div>
          );
        }

        if (isBlock) {
          return <CodeBlockWithCopy code={raw} language={lang} />;
        }

        return (
          <code className={className} {...props}>
            {children}
          </code>
        );
      },
    }}
  >
    {content}
  </ReactMarkdown>
);

interface MarkdownContentProps {
  content: string;
  className?: string;
}

export const MarkdownContent: React.FC<MarkdownContentProps> = React.memo(({ content, className = "" }) => {
  const segments = useMemo(() => splitObsidianCallouts(content), [content]);

  return (
    <div className={`chat-markdown leading-relaxed ${className}`.trim()}>
      {segments.map((seg, idx) => {
        if (seg.kind === "markdown") {
          return <MarkdownSegmentView key={idx} content={seg.content} />;
        }

        const cfg = CALLOUT_STYLES[seg.calloutType] || CALLOUT_STYLES.note;
        const Icon = cfg.Icon;

        if (seg.collapsible) {
          return (
            <details
              key={idx}
              open={seg.defaultOpen}
              className={`group my-3 rounded-xl border ${cfg.border} ${cfg.bg} overflow-hidden`}
            >
              <summary className="px-3.5 py-2.5 flex items-center gap-2 cursor-pointer select-none text-xs font-semibold list-none">
                <ChevronRight
                  className={`w-3.5 h-3.5 ${cfg.titleColor} transition-transform duration-150 group-open:rotate-90`}
                  aria-hidden="true"
                />
                <Icon className={`w-3.5 h-3.5 ${cfg.titleColor}`} aria-hidden="true" />
                <span className={cfg.titleColor}>{seg.title}</span>
              </summary>
              {seg.body && (
                <div className="px-3.5 pb-3 pt-1 text-xs border-t border-white/[0.06]">
                  <MarkdownSegmentView content={seg.body} />
                </div>
              )}
            </details>
          );
        }

        return (
          <div key={idx} className={`my-3 rounded-xl border ${cfg.border} ${cfg.bg} px-3.5 py-2.5`}>
            <div className="flex items-center gap-2 text-xs font-semibold mb-1">
              <Icon className={`w-3.5 h-3.5 ${cfg.titleColor}`} aria-hidden="true" />
              <span className={cfg.titleColor}>{seg.title}</span>
            </div>
            {seg.body && (
              <div className="text-xs">
                <MarkdownSegmentView content={seg.body} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
});
