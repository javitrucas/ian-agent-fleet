/**
 * Obsidian-style live preview for CodeMirror 6.
 *
 * The document is always the exact Markdown file: these extensions only *decorate* it (hide
 * marks away from the cursor, style headings, render [[wikilinks]], callouts, checkboxes and the
 * frontmatter as a properties card). Nothing here rewrites the text, so the file round-trips with
 * Obsidian byte for byte except for what the user types.
 */
import { EditorState, RangeSetBuilder, StateField, type Extension, type Range } from "@codemirror/state";
import { Decoration, type DecorationSet, EditorView, ViewPlugin, type ViewUpdate, WidgetType } from "@codemirror/view";
import { syntaxTree } from "@codemirror/language";

export interface LivePreviewHandlers {
  openLink: (target: string) => void;
}

const WIKILINK_RE = /(!?)\[\[([^\]|#\n]+)(#[^\]|\n]*)?(?:\|([^\]\n]+))?\]\]/g;
const TAG_RE = /(^|[\s(])#([\p{L}\p{N}_][\p{L}\p{N}_/-]*)/gu;
const COMMENT_RE = /%%[\s\S]*?%%/g;
const CALLOUT_RE = /^>\s*\[!([\w-]+)\]([+-]?)\s*(.*)$/;

const CALLOUT_LABELS: Record<string, string> = {
  summary: "Resumen", abstract: "Resumen", tldr: "Resumen", info: "Info", note: "Nota", tip: "Consejo",
  hint: "Consejo", important: "Importante", warning: "Ojo", caution: "Ojo", attention: "Ojo", danger: "Peligro",
  error: "Error", bug: "Fallo", example: "Ejemplo", quote: "Cita", question: "Pregunta", faq: "Pregunta",
  success: "Hecho", check: "Hecho", done: "Hecho", todo: "Pendiente", failure: "Fallo", ian: "Ian",
};

function activeLines(state: EditorState): Set<number> {
  const lines = new Set<number>();
  for (const r of state.selection.ranges) {
    const a = state.doc.lineAt(r.from).number;
    const b = state.doc.lineAt(r.to).number;
    for (let n = a; n <= b; n++) lines.add(n);
  }
  return lines;
}

/** Range of the YAML frontmatter (from 0 to the end of the closing `---` line), or null. */
export function frontmatterRange(state: EditorState): { from: number; to: number; text: string } | null {
  const doc = state.doc;
  if (doc.lines < 2 || doc.line(1).text.trim() !== "---") return null;
  for (let n = 2; n <= Math.min(doc.lines, 400); n++) {
    const t = doc.line(n).text.trim();
    if (t === "---" || t === "...") {
      return { from: 0, to: doc.line(n).to, text: doc.sliceString(doc.line(2).from, doc.line(n).from) };
    }
  }
  return null;
}

// --------------------------------------------------------------------------- widgets

class WikilinkWidget extends WidgetType {
  constructor(readonly target: string, readonly label: string, readonly embed: boolean, readonly h: LivePreviewHandlers) {
    super();
  }
  eq(o: WikilinkWidget) {
    return o.target === this.target && o.label === this.label && o.embed === this.embed;
  }
  toDOM() {
    const a = document.createElement("a");
    a.className = `cm-wikilink-chip${this.embed ? " cm-wikilink-embed" : ""}`;
    a.textContent = this.label;
    a.title = `Abrir «${this.target}»`;
    a.href = "#";
    a.addEventListener("mousedown", (e) => {
      e.preventDefault();
      e.stopPropagation();
      this.h.openLink(this.target);
    });
    return a;
  }
  ignoreEvent() {
    return true;
  }
}

class CheckboxWidget extends WidgetType {
  constructor(readonly checked: boolean, readonly pos: number) {
    super();
  }
  eq(o: CheckboxWidget) {
    return o.checked === this.checked && o.pos === this.pos;
  }
  toDOM(view: EditorView) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.className = "cm-task-box";
    box.checked = this.checked;
    box.setAttribute("aria-label", this.checked ? "Marcar como pendiente" : "Marcar como hecha");
    box.addEventListener("mousedown", (e) => {
      e.preventDefault();
      view.dispatch({ changes: { from: this.pos + 1, to: this.pos + 2, insert: this.checked ? " " : "x" } });
    });
    return box;
  }
  ignoreEvent() {
    return true;
  }
}

class CalloutTitleWidget extends WidgetType {
  constructor(readonly kind: string, readonly title: string) {
    super();
  }
  eq(o: CalloutTitleWidget) {
    return o.kind === this.kind && o.title === this.title;
  }
  toDOM() {
    const span = document.createElement("span");
    span.className = "cm-callout-title";
    span.textContent = this.title || CALLOUT_LABELS[this.kind] || this.kind;
    return span;
  }
}

class HrWidget extends WidgetType {
  toDOM() {
    const hr = document.createElement("span");
    hr.className = "cm-hr";
    return hr;
  }
}

class PropertiesWidget extends WidgetType {
  constructor(readonly yaml: string) {
    super();
  }
  eq(o: PropertiesWidget) {
    return o.yaml === this.yaml;
  }
  toDOM(view: EditorView) {
    const box = document.createElement("div");
    box.className = "cm-properties";
    box.title = "Propiedades (YAML). Pulsa para editarlas.";
    const rows = parseSimpleYaml(this.yaml);
    const head = document.createElement("div");
    head.className = "cm-properties-head";
    head.textContent = rows.length ? "Propiedades" : "Propiedades vacías";
    box.appendChild(head);
    for (const [k, v] of rows.slice(0, 8)) {
      const row = document.createElement("div");
      row.className = "cm-properties-row";
      const key = document.createElement("span");
      key.className = "cm-properties-key";
      key.textContent = k;
      const val = document.createElement("span");
      val.className = "cm-properties-val";
      if (Array.isArray(v)) {
        for (const item of v) {
          const chip = document.createElement("span");
          chip.className = k === "tags" ? "cm-properties-tag" : "cm-properties-chip";
          chip.textContent = k === "tags" ? `#${item}` : item;
          val.appendChild(chip);
        }
      } else {
        val.textContent = v;
      }
      row.append(key, val);
      box.appendChild(row);
    }
    if (rows.length > 8) {
      const more = document.createElement("div");
      more.className = "cm-properties-more";
      more.textContent = `+${rows.length - 8} más`;
      box.appendChild(more);
    }
    box.addEventListener("mousedown", (e) => {
      e.preventDefault();
      view.dispatch({ selection: { anchor: 4 } });
      view.focus();
    });
    return box;
  }
  ignoreEvent() {
    return true;
  }
}

/** Tiny YAML reader for display only (key: value, key: [a, b] and "- item" lists). */
export function parseSimpleYaml(yaml: string): Array<[string, string | string[]]> {
  const out: Array<[string, string | string[]]> = [];
  let current: [string, string[]] | null = null;
  for (const raw of yaml.split("\n")) {
    if (!raw.trim() || raw.trim().startsWith("#")) continue;
    const item = raw.match(/^\s+-\s+(.*)$/) || raw.match(/^-\s+(.*)$/);
    if (item && current) {
      current[1].push(unquote(item[1]));
      continue;
    }
    const kv = raw.match(/^([^\s:][^:]*):\s*(.*)$/);
    if (!kv) continue;
    const key = kv[1].trim();
    const val = kv[2].trim();
    if (!val) {
      current = [key, []];
      out.push(current);
    } else if (val.startsWith("[") && val.endsWith("]")) {
      current = null;
      out.push([key, val.slice(1, -1).split(",").map((s) => unquote(s.trim())).filter(Boolean)]);
    } else {
      current = null;
      out.push([key, unquote(val)]);
    }
  }
  return out;
}

function unquote(s: string): string {
  return s.replace(/^(['"])(.*)\1$/, "$2");
}

// --------------------------------------------------------------------------- frontmatter (block)

function frontmatterField(): Extension {
  const build = (state: EditorState): DecorationSet => {
    const fm = frontmatterRange(state);
    if (!fm) return Decoration.none;
    const sel = state.selection.main;
    if (sel.from <= fm.to + 1 && state.selection.ranges.some((r) => r.from <= fm.to)) {
      // Editing the properties: show the raw YAML, styled.
      const b = new RangeSetBuilder<Decoration>();
      const last = state.doc.lineAt(fm.to).number;
      for (let n = 1; n <= last; n++) b.add(state.doc.line(n).from, state.doc.line(n).from, Decoration.line({ class: "cm-frontmatter-line" }));
      return b.finish();
    }
    return Decoration.set([Decoration.replace({ widget: new PropertiesWidget(fm.text), block: true }).range(fm.from, fm.to)]);
  };
  return StateField.define<DecorationSet>({
    create: build,
    update(value, tr) {
      return tr.docChanged || tr.selection ? build(tr.state) : value;
    },
    provide: (f) => EditorView.decorations.from(f),
  });
}

// --------------------------------------------------------------------------- inline decorations

function buildInline(view: EditorView, h: LivePreviewHandlers): DecorationSet {
  const { state } = view;
  const active = activeLines(state);
  const fm = frontmatterRange(state);
  const decos: Range<Decoration>[] = [];
  const hide = Decoration.replace({});
  const isActive = (pos: number) => active.has(state.doc.lineAt(pos).number);
  const skip = (pos: number) => fm !== null && pos <= fm.to;

  for (const { from, to } of view.visibleRanges) {
    syntaxTree(state).iterate({
      from,
      to,
      enter: (node) => {
        if (skip(node.from)) return;
        const name = node.name;
        const m = /^ATXHeading(\d)$/.exec(name);
        if (m) {
          decos.push(Decoration.line({ class: `cm-h cm-h${m[1]}` }).range(state.doc.lineAt(node.from).from));
          return;
        }
        if (name === "HeaderMark") {
          if (!isActive(node.from)) {
            const after = state.doc.sliceString(node.to, node.to + 1) === " " ? node.to + 1 : node.to;
            decos.push(hide.range(node.from, after));
          }
          return;
        }
        if (name === "EmphasisMark" || name === "CodeMark" || name === "StrikethroughMark") {
          if (!isActive(node.from)) {
            const line = state.doc.lineAt(node.from);
            // Fenced code marks (```) stay visible; inline ones hide.
            if (name !== "CodeMark" || !state.doc.sliceString(line.from, line.to).trimStart().startsWith("```")) {
              decos.push(hide.range(node.from, node.to));
            }
          }
          return;
        }
        if (name === "StrongEmphasis") decos.push(Decoration.mark({ class: "cm-strong" }).range(node.from, node.to));
        else if (name === "Emphasis") decos.push(Decoration.mark({ class: "cm-em" }).range(node.from, node.to));
        else if (name === "Strikethrough") decos.push(Decoration.mark({ class: "cm-strike" }).range(node.from, node.to));
        else if (name === "InlineCode") decos.push(Decoration.mark({ class: "cm-inline-code" }).range(node.from, node.to));
        else if (name === "FencedCode") {
          for (let p = node.from; p <= node.to; ) {
            const line = state.doc.lineAt(p);
            decos.push(Decoration.line({ class: "cm-codeblock" }).range(line.from));
            p = line.to + 1;
          }
        } else if (name === "Blockquote") {
          const first = state.doc.lineAt(node.from);
          const cm = CALLOUT_RE.exec(first.text);
          const kind = cm ? cm[1].toLowerCase() : "";
          for (let p = node.from; p <= node.to; ) {
            const line = state.doc.lineAt(p);
            const cls = cm ? `cm-callout cm-callout-${kind}${line.number === first.number ? " cm-callout-first" : ""}` : "cm-quote";
            decos.push(Decoration.line({ class: cls }).range(line.from));
            p = line.to + 1;
          }
          if (cm && !isActive(first.from)) {
            const start = first.text.indexOf("[!");
            decos.push(
              Decoration.replace({ widget: new CalloutTitleWidget(kind, cm[3]) }).range(first.from + start, first.to),
            );
          }
        } else if (name === "QuoteMark") {
          if (!isActive(node.from)) {
            const after = state.doc.sliceString(node.to, node.to + 1) === " " ? node.to + 1 : node.to;
            decos.push(hide.range(node.from, after));
          }
        } else if (name === "TaskMarker") {
          if (!isActive(node.from)) {
            const checked = /x/i.test(state.doc.sliceString(node.from, node.to));
            decos.push(Decoration.replace({ widget: new CheckboxWidget(checked, node.from) }).range(node.from, node.to));
            if (checked) {
              const line = state.doc.lineAt(node.from);
              if (node.to + 1 < line.to) decos.push(Decoration.mark({ class: "cm-task-done" }).range(node.to + 1, line.to));
            }
          }
        } else if (name === "ListMark") {
          const mark = state.doc.sliceString(node.from, node.to);
          if (!isActive(node.from) && /^[-*+]$/.test(mark)) {
            const next = state.doc.sliceString(node.to, node.to + 3);
            if (/^ \[[ xX]\]/.test(next)) decos.push(hide.range(node.from, node.to + 1));
            else decos.push(Decoration.replace({ widget: new BulletWidget() }).range(node.from, node.to));
          }
        } else if (name === "HorizontalRule") {
          if (!isActive(node.from)) decos.push(Decoration.replace({ widget: new HrWidget() }).range(node.from, node.to));
        } else if (name === "URL" || name === "LinkMark") {
          decos.push(Decoration.mark({ class: "cm-md-link" }).range(node.from, node.to));
        }
      },
    });

    const text = state.doc.sliceString(from, to);
    for (const mm of text.matchAll(WIKILINK_RE)) {
      const start = from + (mm.index ?? 0);
      const end = start + mm[0].length;
      if (skip(start)) continue;
      const target = mm[2].trim();
      const label = (mm[4] || mm[2] + (mm[3] || "")).trim();
      if (isActive(start)) decos.push(Decoration.mark({ class: "cm-wikilink-src" }).range(start, end));
      else decos.push(Decoration.replace({ widget: new WikilinkWidget(target, label, mm[1] === "!", h) }).range(start, end));
    }
    for (const mm of text.matchAll(TAG_RE)) {
      const start = from + (mm.index ?? 0) + mm[1].length;
      if (skip(start)) continue;
      const lineText = state.doc.lineAt(start).text;
      if (/^#{1,6}\s/.test(lineText) && state.doc.lineAt(start).from === start) continue;
      decos.push(Decoration.mark({ class: "cm-tag" }).range(start, start + mm[2].length + 1));
    }
    for (const mm of text.matchAll(COMMENT_RE)) {
      const start = from + (mm.index ?? 0);
      if (skip(start)) continue;
      decos.push(Decoration.mark({ class: "cm-obsidian-comment" }).range(start, start + mm[0].length));
    }
  }
  return Decoration.set(decos, true);
}

class BulletWidget extends WidgetType {
  eq() { return true; }
  toDOM() {
    const el = document.createElement("span");
    el.className = "cm-bullet";
    el.textContent = "•";
    el.setAttribute("aria-hidden", "true");
    return el;
  }
}

function inlinePlugin(h: LivePreviewHandlers): Extension {
  return ViewPlugin.fromClass(
    class {
      decorations: DecorationSet;
      constructor(view: EditorView) {
        this.decorations = buildInline(view, h);
      }
      update(u: ViewUpdate) {
        if (u.docChanged || u.viewportChanged || u.selectionSet || syntaxTree(u.startState) !== syntaxTree(u.state)) {
          this.decorations = buildInline(u.view, h);
        }
      }
    },
    { decorations: (v) => v.decorations },
  );
}

/** Ctrl/Cmd-click on a wikilink being edited opens it too. */
function linkClick(h: LivePreviewHandlers): Extension {
  return EditorView.domEventHandlers({
    mousedown(e, view) {
      if (!(e.metaKey || e.ctrlKey)) return false;
      const pos = view.posAtCoords({ x: e.clientX, y: e.clientY });
      if (pos == null) return false;
      const line = view.state.doc.lineAt(pos);
      for (const mm of line.text.matchAll(WIKILINK_RE)) {
        const s = line.from + (mm.index ?? 0);
        if (pos >= s && pos <= s + mm[0].length) {
          e.preventDefault();
          h.openLink(mm[2].trim());
          return true;
        }
      }
      return false;
    },
  });
}

export function livePreview(h: LivePreviewHandlers): Extension {
  return [frontmatterField(), inlinePlugin(h), linkClick(h)];
}
