import type { EditorView } from "@codemirror/view";
import { EditorSelection } from "@codemirror/state";
import { undo, redo } from "@codemirror/commands";
import { startCompletion } from "@codemirror/autocomplete";

/**
 * Acciones de la barra del editor. Solo insertan o envuelven texto Markdown: el archivo sigue siendo
 * el Markdown de siempre (compatible con Obsidian); nada se reserializa.
 */
export type EditorAction = "undo" | "redo" | "bold" | "italic" | "heading" | "list" | "task" | "link" | "tag";

function wrap(view: EditorView, mark: string) {
  const { state } = view;
  const changes = state.changeByRange((range) => {
    const before = state.sliceDoc(range.from - mark.length, range.from);
    const after = state.sliceDoc(range.to, range.to + mark.length);
    if (before === mark && after === mark) {
      // Ya envuelto: quitar las marcas.
      return {
        changes: [
          { from: range.from - mark.length, to: range.from },
          { from: range.to, to: range.to + mark.length },
        ],
        range: EditorSelection.range(range.from - mark.length, range.to - mark.length),
      };
    }
    return {
      changes: [{ from: range.from, insert: mark }, { from: range.to, insert: mark }],
      range: EditorSelection.range(range.from + mark.length, range.to + mark.length),
    };
  });
  view.dispatch(changes, { scrollIntoView: true, userEvent: "input" });
}

function prefixLines(view: EditorView, prefix: string, isPrefixed: (line: string) => boolean) {
  const { state } = view;
  const seen = new Set<number>();
  const edits: Array<{ from: number; to?: number; insert: string }> = [];
  for (const r of state.selection.ranges) {
    const first = state.doc.lineAt(r.from).number;
    const last = state.doc.lineAt(r.to).number;
    for (let n = first; n <= last; n++) {
      if (seen.has(n)) continue;
      seen.add(n);
      const line = state.doc.line(n);
      const m = isPrefixed(line.text);
      edits.push(m ? { from: line.from, to: line.from + prefix.length, insert: "" } : { from: line.from, insert: prefix });
    }
  }
  view.dispatch({ changes: edits, scrollIntoView: true, userEvent: "input" });
}

function heading(view: EditorView) {
  const { state } = view;
  const line = state.doc.lineAt(state.selection.main.head);
  const m = /^(#{1,6})\s+/.exec(line.text);
  // Sin título → «## »; con título → quitarlo (ciclo corto, sin sorpresas).
  view.dispatch({
    changes: m ? { from: line.from, to: line.from + m[0].length, insert: "" } : { from: line.from, insert: "## " },
    scrollIntoView: true,
    userEvent: "input",
  });
}

function insertTrigger(view: EditorView, open: string, close: string) {
  const { from, to } = view.state.selection.main;
  const selected = view.state.sliceDoc(from, to);
  view.dispatch({
    changes: { from, to, insert: `${open}${selected}${close}` },
    selection: { anchor: from + open.length + selected.length },
    userEvent: "input",
  });
  startCompletion(view);
}

function insertTag(view: EditorView) {
  const { from, to, empty } = view.state.selection.main;
  if (empty) {
    // En medio de una palabra, un espacio antes para que sea una etiqueta de verdad.
    const prev = view.state.sliceDoc(Math.max(0, from - 1), from);
    const lead = prev && !/\s/.test(prev) ? " " : "";
    view.dispatch({ changes: { from, insert: `${lead}#` }, selection: { anchor: from + lead.length + 1 }, userEvent: "input" });
    startCompletion(view);
  } else {
    // Con texto seleccionado, se convierte en etiqueta anteponiendo «#».
    view.dispatch({ changes: { from, insert: "#" }, selection: { anchor: from + 1, head: to + 1 }, userEvent: "input" });
  }
}

export function runEditorAction(view: EditorView | null, action: EditorAction): void {
  if (!view) return;
  view.focus();
  switch (action) {
    case "undo": undo(view); break;
    case "redo": redo(view); break;
    case "bold": wrap(view, "**"); break;
    case "italic": wrap(view, "*"); break;
    case "heading": heading(view); break;
    case "list": prefixLines(view, "- ", (t) => /^- (?!\[[ xX]\])/.test(t)); break;
    case "task": prefixLines(view, "- [ ] ", (t) => /^- \[ \] /.test(t)); break;
    case "link": insertTrigger(view, "[[", "]]"); break;
    case "tag": insertTag(view); break;
  }
}
