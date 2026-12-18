import React, { useEffect, useRef } from "react";
import { EditorState, Compartment } from "@codemirror/state";
import { EditorView, keymap, placeholder as cmPlaceholder, drawSelection, highlightActiveLine } from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, indentWithTab, undoDepth, redoDepth } from "@codemirror/commands";
import { markdown, markdownLanguage } from "@codemirror/lang-markdown";
import { autocompletion, closeBrackets, type CompletionContext, type CompletionResult } from "@codemirror/autocomplete";
import { searchKeymap, highlightSelectionMatches } from "@codemirror/search";
import { livePreview } from "./livePreview";

export interface NoteEditorProps {
  /** Identity of the document: a new value resets the editor (another note). */
  docKey: string;
  value: string;
  onChange: (text: string) => void;
  onOpenLink: (target: string) => void;
  noteTitles: string[];
  tags: string[];
  readOnly?: boolean;
  autoFocus?: boolean;
  /** Se avisa cuando cambia lo que se puede deshacer / rehacer (para la barra del editor). */
  onHistoryState?: (s: { undo: boolean; redo: boolean }) => void;
  /** Filled with the live editor (to jump to a line, focus…). */
  viewRef?: React.MutableRefObject<EditorView | null>;
}

function completions(titles: () => string[], tags: () => string[]) {
  return (ctx: CompletionContext): CompletionResult | null => {
    const link = ctx.matchBefore(/\[\[[^\]\n]*$/);
    if (link) {
      const typed = link.text.slice(2);
      const hasClose = ctx.state.sliceDoc(ctx.pos, ctx.pos + 2) === "]]";
      return {
        from: link.from + 2,
        options: titles().map((t) => ({ label: t, type: "text", apply: hasClose ? t : `${t}]]`, boost: t.toLowerCase().startsWith(typed.toLowerCase()) ? 1 : 0 })),
        validFor: /^[^\]\n]*$/,
      };
    }
    const tag = ctx.matchBefore(/(^|\s)#[\p{L}\p{N}_/-]*$/u);
    if (tag && (ctx.explicit || tag.text.trim().length > 1)) {
      const start = tag.from + tag.text.indexOf("#") + 1;
      return { from: start, options: tags().map((t) => ({ label: t, type: "keyword" })), validFor: /^[\p{L}\p{N}_/-]*$/u };
    }
    return null;
  };
}

const theme = EditorView.theme({
  "&": { color: "var(--text-primary)", backgroundColor: "transparent", fontSize: "16px", height: "100%" },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: "var(--font-sans)", lineHeight: "1.72", overflow: "auto" },
  ".cm-content": { maxWidth: "720px", margin: "0 auto", padding: "28px 28px 40vh", caretColor: "var(--accent-amber)" },
  ".cm-line": { padding: "0" },
  ".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--accent-amber)", borderLeftWidth: "2px" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection": { backgroundColor: "color-mix(in srgb, var(--accent-amber) 26%, transparent) !important" },
  ".cm-activeLine": { backgroundColor: "transparent" },
  ".cm-placeholder": { color: "var(--text-muted)" },
  ".cm-tooltip": { backgroundColor: "var(--dropdown-bg)", border: "1px solid var(--border-subtle)", borderRadius: "12px", overflow: "hidden", boxShadow: "var(--shadow-float, 0 12px 40px rgba(0,0,0,.25))" },
  ".cm-tooltip-autocomplete ul li": { padding: "6px 12px", fontFamily: "var(--font-sans)", fontSize: "13px", color: "var(--text-secondary)" },
  ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "color-mix(in srgb, var(--accent-amber) 18%, transparent)", color: "var(--text-primary)" },
  ".cm-completionIcon": { display: "none" },
  ".cm-panels": { backgroundColor: "var(--dropdown-bg)", color: "var(--text-primary)", borderColor: "var(--border-subtle)" },
  ".cm-searchMatch": { backgroundColor: "color-mix(in srgb, var(--accent-amber) 22%, transparent)" },
});

export const NoteEditor: React.FC<NoteEditorProps> = ({ docKey, value, onChange, onOpenLink, noteTitles, tags, readOnly, autoFocus, viewRef, onHistoryState }) => {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const titlesRef = useRef(noteTitles);
  const tagsRef = useRef(tags);
  const onChangeRef = useRef(onChange);
  const onOpenRef = useRef(onOpenLink);
  const onHistoryRef = useRef(onHistoryState);
  onHistoryRef.current = onHistoryState;
  const roCompartment = useRef(new Compartment());
  titlesRef.current = noteTitles;
  tagsRef.current = tags;
  onChangeRef.current = onChange;
  onOpenRef.current = onOpenLink;

  useEffect(() => {
    if (!host.current) return;
    // Start the cursor after the frontmatter so the note opens with the properties card.
    const fmEnd = /^---\r?\n[\s\S]*?\r?\n---[ \t]*(\r?\n|$)/.exec(value);
    const start = fmEnd ? Math.min(value.length, fmEnd[0].length) : 0;
    const state = EditorState.create({
      doc: value,
      selection: { anchor: start },
      extensions: [
        history(),
        drawSelection(),
        highlightActiveLine(),
        highlightSelectionMatches(),
        closeBrackets(),
        EditorView.lineWrapping,
        markdown({ base: markdownLanguage, addKeymap: true }),
        autocompletion({ override: [completions(() => titlesRef.current, () => tagsRef.current)], icons: false }),
        keymap.of([...defaultKeymap, ...historyKeymap, ...searchKeymap, indentWithTab]),
        cmPlaceholder("Empieza a escribir… usa [[ para enlazar otra nota y # para etiquetar"),
        livePreview({ openLink: (t) => onOpenRef.current(t) }),
        roCompartment.current.of(EditorState.readOnly.of(!!readOnly)),
        theme,
        EditorView.contentAttributes.of({ "aria-label": "Editor de la nota", spellcheck: "true", lang: "es" }),
        EditorView.updateListener.of((u) => {
          if (u.docChanged) onChangeRef.current(u.state.doc.toString());
          if (u.docChanged || u.transactions.length) onHistoryRef.current?.({ undo: undoDepth(u.state) > 0, redo: redoDepth(u.state) > 0 });
        }),
      ],
    });
    const v = new EditorView({ state, parent: host.current });
    view.current = v;
    onHistoryRef.current?.({ undo: false, redo: false });
    if (viewRef) viewRef.current = v;
    if (autoFocus) v.focus();
    return () => {
      v.destroy();
      view.current = null;
      if (viewRef) viewRef.current = null;
    };
    // A different note gets a fresh editor (own undo history).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [docKey]);

  // External replacement of the same note (e.g. reload after a conflict).
  useEffect(() => {
    const v = view.current;
    if (!v) return;
    const cur = v.state.doc.toString();
    if (cur !== value) v.dispatch({ changes: { from: 0, to: cur.length, insert: value } });
  }, [value]);

  useEffect(() => {
    view.current?.dispatch({ effects: roCompartment.current.reconfigure(EditorState.readOnly.of(!!readOnly)) });
  }, [readOnly]);

  return <div ref={host} className="note-editor h-full min-h-0" />;
};

export default NoteEditor;
