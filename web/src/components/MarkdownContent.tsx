import React, { Suspense, createContext, lazy, useContext, useEffect, useMemo, useState } from "react";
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
  Link2,
  Sparkles,
  Volume2,
  X,
} from "lucide-react";

const IMAGE_EMBED_RE = /!\[\[([^\|\]]+?\.(?:webp|png|jpe?g|gif|svg))(?:\|([^\]]*))?\]\]/gi;
const AUDIO_EMBED_RE = /!\[\[([^\|\]]+?\.(?:ogg|mp3|m4a|wav))(?:\|([^\]]*))?\]\]/gi;

// `[[Nota]]` / `[[Nota|alias]]` / `[[Nota#Sección]]` → internal link handled by the notes reader.
const WIKILINK_RE = /(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]/g;

/** Opens a wikilink target inside the app (provided by the notes reader). */
export const WikiLinkContext = createContext<((target: string) => void) | null>(null);

// Obsidian comments (`%% … %%`) are invisible in Obsidian; hide them here too.
// Fence-aware so Mermaid `%%{init}%%` directives inside code blocks survive.
function stripObsidianComments(raw: string): string {
  if (!raw || !raw.includes("%%")) return raw;
  const parts = raw.split(/(^\s*```[\s\S]*?^\s*```\s*$)/m);
  return parts.map((part) => (/^\s*```/.test(part) ? part : part.replace(/%%[\s\S]*?%%\n?/g, ""))).join("");
}

function preprocessObsidianEmbeds(raw: string): string {
  const lines = (raw || "").split(/\r?\n/);
  let inFence = false;
  return lines
    .map((line) => {
      if (/^\s*```/.test(line)) {
        inFence = !inFence;
        return line;
      }
      if (inFence) return line;
      let out = line.replace(IMAGE_EMBED_RE, (_m, pathPart: string, altPart?: string) => {
        const cleanPath = pathPart.trim();
        const alt = (altPart || cleanPath.split("/").pop() || "Imagen").trim();
        return `![${alt}](ian-asset://${encodeURIComponent(cleanPath)})`;
      });
      out = out.replace(AUDIO_EMBED_RE, (_m, pathPart: string, labelPart?: string) => {
        const cleanPath = pathPart.trim();
        const label = (labelPart || cleanPath.split("/").pop() || "Audio").trim();
        return `[${label}](ian-audio://${encodeURIComponent(cleanPath)})`;
      });
      out = out.replace(WIKILINK_RE, (_m, target: string, alias?: string) => {
        const label = (alias || target).trim().replace(/[[\]]/g, "");
        return `[${label}](#wiki:${encodeURIComponent(target.trim())})`;
      });
      return out;
    })
    .join("\n");
}

function safeUrlTransform(url: string): string {
  const trimmed = (url || "").trim();
  if (
    trimmed.startsWith("ian-asset://") ||
    trimmed.startsWith("ian-audio://") ||
    trimmed.startsWith("https://") ||
    trimmed.startsWith("http://") ||
    trimmed.startsWith("/") ||
    trimmed.startsWith("#") ||
    trimmed.startsWith("mailto:")
  ) {
    return trimmed;
  }
  return "";
}

function resolveAssetApiUrl(rawUrl: string): string {
  const encoded = rawUrl.replace(/^ian-(?:asset|audio):\/\//, "");
  const decoded = decodeURIComponent(encoded).replace(/^\/+/, "");
  const safePath = decoded
    .split("/")
    .map((seg) => encodeURIComponent(seg))
    .join("/");
  return `/api/notes/asset/${safePath}`;
}

const MermaidArtifact = lazy(() => import("./artifacts/MermaidArtifact"));

type CalloutKind = "summary" | "note" | "todo" | "warning" | "tip" | "important" | "ian";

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
    titleColor: "text-ink-amber",
    label: "Resumen",
    Icon: BookOpen,
  },
  note: {
    border: "border-sky-400/30",
    bg: "bg-sky-500/[0.06]",
    titleColor: "text-ink-sky",
    label: "Nota",
    Icon: Info,
  },
  todo: {
    border: "border-emerald-400/30",
    bg: "bg-emerald-500/[0.06]",
    titleColor: "text-ink-emerald",
    label: "Tareas",
    Icon: CheckSquare,
  },
  warning: {
    border: "border-rose-400/35",
    bg: "bg-rose-500/[0.08]",
    titleColor: "text-ink-rose",
    label: "Aviso",
    Icon: AlertTriangle,
  },
  tip: {
    border: "border-emerald-400/30",
    bg: "bg-emerald-500/[0.06]",
    titleColor: "text-ink-emerald",
    label: "Consejo",
    Icon: Lightbulb,
  },
  important: {
    border: "border-amber-400/35",
    bg: "bg-amber-500/[0.08]",
    titleColor: "text-ink-amber",
    label: "Importante",
    Icon: Sparkles,
  },
  // Agent-managed block: visually "not your text" (dashed, violet = Ian).
  ian: {
    border: "border-ian/35 border-dashed",
    bg: "bg-ian/[0.06]",
    titleColor: "text-ink-indigo",
    label: "Ian",
    Icon: Sparkles,
  },
};

const CALLOUT_HEADER_RE =
  /^>\s*\[!(summary|note|todo|warning|tip|important|ian)\]([+-])?(?:\s+(.*))?$/i;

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
    <div className="md-code my-2.5 rounded-xl overflow-hidden border border-fg/10 bg-well">
      <div className="md-code__head px-3 py-1.5 border-b border-fg/8 flex items-center justify-between text-[10.5px] text-fg-2 bg-fg/[0.02]">
        <span className="font-mono uppercase tracking-wider">{language || "código"}</span>
        <button
          type="button"
          onClick={handleCopy}
          aria-label="Copiar bloque de código"
          className="pressable inline-flex items-center gap-1 px-1.5 py-0.5 rounded hover:bg-fg/10 text-fg-2 hover:text-fg"
        >
          {copied ? <Check className="w-3 h-3 text-ink-emerald" aria-hidden="true" /> : <Copy className="w-3 h-3" aria-hidden="true" />}
          {copied ? "Copiado" : "Copiar"}
        </button>
      </div>
      <pre className="p-3 overflow-x-auto text-xs leading-relaxed font-mono text-fg m-0">
        <code>{code}</code>
      </pre>
    </div>
  );
};

const MarkdownSegmentView: React.FC<{
  content: string;
  onExpandImage: (src: string, alt: string) => void;
}> = ({ content, onExpandImage }) => {
  const normalized = useMemo(() => preprocessObsidianEmbeds(content), [content]);
  const openWikiLink = useContext(WikiLinkContext);
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      urlTransform={safeUrlTransform}
      components={{
        img: ({ src, alt }) => {
          const rawSrc = src || "";
          const resolvedSrc = rawSrc.startsWith("ian-asset://")
            ? resolveAssetApiUrl(rawSrc)
            : rawSrc;
          const cleanAlt = alt || "Imagen adjunta";
          return (
            <button
              type="button"
              onClick={() => onExpandImage(resolvedSrc, cleanAlt)}
              className="md-img block my-2.5 rounded-xl overflow-hidden border border-fg/12 bg-well hover:border-amber-400/45 transition-colors cursor-zoom-in focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/75"
              title="Ampliar imagen"
            >
              <img
                src={resolvedSrc}
                alt={cleanAlt}
                loading="lazy"
                className="max-h-80 w-auto object-contain block"
              />
            </button>
          );
        },
        a: ({ href, children }) => {
          const rawHref = href || "";
          if (rawHref.startsWith("ian-audio://")) {
            const audioSrc = resolveAssetApiUrl(rawHref);
            return (
              <span className="my-2.5 flex flex-col gap-1.5 rounded-xl border border-fg/10 bg-fg/[0.03] px-3 py-2.5">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-ink-amber">
                  <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                  {children}
                </span>
                <audio controls preload="metadata" src={audioSrc} className="w-full h-9" />
              </span>
            );
          }
          if (rawHref.startsWith("#wiki:")) {
            const target = decodeURIComponent(rawHref.slice(6));
            if (!openWikiLink) return <span className="text-ink-indigo">{children}</span>;
            return (
              <button
                type="button"
                onClick={() => openWikiLink(target)}
                className="wikilink inline items-baseline gap-0.5 text-ink-amber underline decoration-amber-300/40 underline-offset-2 hover:decoration-amber-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/70 rounded-sm"
                title={`Abrir «${target}»`}
              >
                <Link2 className="inline w-3 h-3 mr-0.5 -mt-0.5 opacity-70" aria-hidden="true" />
                {children}
              </button>
            );
          }
          return (
            <a href={rawHref} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          );
        },
      table: ({ children }) => (
        <div className="md-table my-3 overflow-x-auto rounded-xl border border-fg/10 bg-fg/[0.015]">
          <table className="w-full border-collapse text-xs">{children}</table>
        </div>
      ),
      th: ({ children, style }) => (
        <th
          style={style}
          className="px-3 py-2 text-left font-semibold text-ink-amber bg-fg/[0.04] border-b border-fg/10"
        >
          {children}
        </th>
      ),
      // Texto en la fuente normal; cifras con dígitos tabulares y sin partir ("141,47 €" nunca en 2 líneas).
      td: ({ children, style }) => {
        const text = React.Children.toArray(children)
          .map((c) => (typeof c === "string" || typeof c === "number" ? String(c) : ""))
          .join("")
          .trim();
        const numeric = /^[-+−]?[\d.,\s]+\s*(€|%|eur|km|min|h|kg|ppm|kcal)?$/i.test(text);
        return (
          <td
            style={style}
            className={`px-3 py-2 border-b border-fg/[0.06] align-top tabular-nums ${numeric ? "whitespace-nowrap" : ""}`}
          >
            {children}
          </td>
        );
      },
      pre: ({ children }) => <>{children}</>,
      code: ({ className, children, ...props }) => {
        const match = /language-([a-zA-Z0-9_-]+)/.exec(className || "");
        const lang = (match?.[1] || "").toLowerCase();
        const raw = String(children ?? "").replace(/\n$/, "");
        const isBlock = Boolean(match) || raw.includes("\n");

        if (isBlock && lang === "mermaid") {
          return (
            <div className="md-mermaid my-3 rounded-xl border border-fg/10 bg-[var(--artifact-canvas)] overflow-hidden">
              <Suspense
                fallback={
                  <div className="p-4 text-xs text-fg-2">Renderizando diagrama Mermaid...</div>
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
    {normalized}
  </ReactMarkdown>
  );
};

interface MarkdownContentProps {
  content: string;
  className?: string;
}

export const MarkdownContent: React.FC<MarkdownContentProps> = React.memo(({ content, className = "" }) => {
  const segments = useMemo(() => splitObsidianCallouts(stripObsidianComments(content)), [content]);
  const [lightboxImage, setLightboxImage] = useState<{ src: string; alt: string } | null>(null);

  useEffect(() => {
    if (!lightboxImage) return undefined;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setLightboxImage(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [lightboxImage]);

  const handleExpandImage = (src: string, alt: string) => setLightboxImage({ src, alt });

  return (
    <div className={`chat-markdown leading-relaxed ${className}`.trim()}>
      {segments.map((seg, idx) => {
        if (seg.kind === "markdown") {
          return <MarkdownSegmentView key={idx} content={seg.content} onExpandImage={handleExpandImage} />;
        }

        const cfg = CALLOUT_STYLES[seg.calloutType] || CALLOUT_STYLES.note;
        const Icon = cfg.Icon;

        if (seg.collapsible) {
          return (
            <details
              key={idx}
              open={seg.defaultOpen}
              className={`md-callout group my-3 rounded-xl border ${cfg.border} ${cfg.bg} overflow-hidden`}
              data-callout={seg.calloutType}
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
                <div className="px-3.5 pb-3 pt-1 text-xs border-t border-fg/[0.06]">
                  <MarkdownSegmentView content={seg.body} onExpandImage={handleExpandImage} />
                </div>
              )}
            </details>
          );
        }

        return (
          <div key={idx} data-callout={seg.calloutType} className={`md-callout my-3 rounded-xl border ${cfg.border} ${cfg.bg} px-3.5 py-2.5`}>
            <div className="flex items-center gap-2 text-xs font-semibold mb-1">
              <Icon className={`w-3.5 h-3.5 ${cfg.titleColor}`} aria-hidden="true" />
              <span className={cfg.titleColor}>{seg.title}</span>
            </div>
            {seg.body && (
              <div className="text-xs">
                <MarkdownSegmentView content={seg.body} onExpandImage={handleExpandImage} />
              </div>
            )}
          </div>
        );
      })}

      {lightboxImage && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={lightboxImage.alt}
          onClick={() => setLightboxImage(null)}
          className="md-lightbox fixed inset-0 z-[90] bg-black/80 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <button
            type="button"
            onClick={() => setLightboxImage(null)}
            aria-label="Cerrar imagen"
            className="pressable absolute top-4 right-4 p-2 rounded-full bg-fg/10 hover:bg-fg/20 text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400"
          >
            <X className="w-5 h-5" aria-hidden="true" />
          </button>
          <img
            src={lightboxImage.src}
            alt={lightboxImage.alt}
            onClick={(e) => e.stopPropagation()}
            className="max-w-[92vw] max-h-[88vh] rounded-2xl border border-fg/15 object-contain shadow-2xl"
          />
        </div>
      )}
    </div>
  );
});
