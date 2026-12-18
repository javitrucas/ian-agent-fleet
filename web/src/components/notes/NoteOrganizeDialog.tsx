import React, { useEffect, useId, useRef, useState } from "react";
import { AlertTriangle, FolderInput, Loader2, PencilLine, Shield } from "lucide-react";
import { ModalShell } from "../uiMotion";
import { Button } from "../ui/kit";
import { folderLabel, isAgentPath } from "../../utils/notes";
import { movableFolders } from "./noteActions";

export type OrganizeMode = "rename" | "move";

interface DialogProps {
  mode: OrganizeMode | null;
  /** Ruta actual de la nota (`Carpeta/Nombre.md`). */
  path: string;
  folders: string[];
  onClose: () => void;
  /** Devuelve el mensaje de error (se muestra en el diálogo) o `null` si salió bien. */
  onSubmit: (mode: OrganizeMode, value: string) => Promise<string | null>;
}

const folderPretty = (f: string) => f.split("/").map((p) => folderLabel(p === "_ian" ? "_ian" : p)).join(" › ");

const Form: React.FC<{ mode: OrganizeMode; path: string; folders: string[]; onClose: () => void; onSubmit: DialogProps["onSubmit"] }> = ({ mode, path, folders, onClose, onSubmit }) => {
  const uid = useId();
  const stem = (path.split("/").pop() || path).replace(/\.md$/i, "");
  const options = movableFolders(folders, path);
  const [value, setValue] = useState(mode === "rename" ? stem : options[0] ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fieldRef = useRef<HTMLInputElement & HTMLSelectElement>(null);
  const inIan = isAgentPath(path);
  const rootNote = !path.includes("/");

  useEffect(() => {
    const id = requestAnimationFrame(() => {
      fieldRef.current?.focus();
      if (mode === "rename") fieldRef.current?.select();
    });
    return () => cancelAnimationFrame(id);
  }, [mode]);

  const unchanged = mode === "rename" ? !value.trim() || value.trim() === stem : !value;
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy || unchanged) return;
    setBusy(true);
    setError(null);
    const err = await onSubmit(mode, value.trim());
    if (err) { setError(err); setBusy(false); }
  };

  const Icon = mode === "rename" ? PencilLine : FolderInput;
  return (
    <form onSubmit={submit} className="note-dialog__form" noValidate>
      <div className="note-dialog__head">
        <span className="note-dialog__ico" aria-hidden="true"><Icon className="w-4 h-4" /></span>
        <div className="min-w-0">
          <h2 id="note-dialog-label" className="note-dialog__title">{mode === "rename" ? "Renombrar nota" : "Mover a otra carpeta"}</h2>
          <p className="note-dialog__sub truncate" title={path}>{path}</p>
        </div>
      </div>

      {inIan && (
        <div role="note" className="note-zone note-dialog__zone">
          <Shield className="w-3.5 h-3.5 mt-0.5 shrink-0 text-ink-indigo" aria-hidden="true" />
          <p><strong>Zona automática de Ian.</strong> Si {mode === "rename" ? "la renombras" : "la mueves"}, es posible que Ian la regenere o la vuelva a crear en su sitio.</p>
        </div>
      )}

      {mode === "rename" ? (
        <div className="note-dialog__field">
          <label htmlFor={`${uid}-f`}>Nombre de la nota</label>
          <input
            id={`${uid}-f`}
            ref={fieldRef}
            value={value}
            onChange={(e) => { setValue(e.target.value); setError(null); }}
            autoComplete="off"
            spellCheck={false}
            aria-describedby={`${uid}-h`}
            aria-invalid={!!error}
            maxLength={120}
          />
          <p id={`${uid}-h`} className="note-dialog__hint">
            Cambia el nombre del archivo, en la misma carpeta. Los caracteres no válidos (<code>/ : * ? # [ ]</code>…) se quitan. Los enlaces <code>[[…]]</code> de otras notas al nombre anterior no se reescriben solos.
          </p>
          {rootNote && <p className="note-dialog__hint">Las notas sueltas en la raíz del vault no se renombran desde aquí.</p>}
        </div>
      ) : (
        <div className="note-dialog__field">
          <label htmlFor={`${uid}-f`}>Carpeta de destino</label>
          {options.length ? (
            <select
              id={`${uid}-f`}
              ref={fieldRef}
              value={value}
              onChange={(e) => { setValue(e.target.value); setError(null); }}
              aria-describedby={`${uid}-h`}
              aria-invalid={!!error}
            >
              {options.map((f) => <option key={f} value={f}>{folderPretty(f)}</option>)}
            </select>
          ) : (
            <p className="note-dialog__hint">No hay otra carpeta {inIan ? "de la zona de Ian" : "tuya"} a la que mover esta nota.</p>
          )}
          <p id={`${uid}-h`} className="note-dialog__hint">
            Mantiene el nombre del archivo. No se mueven notas entre tu zona y la zona de Ian.
          </p>
        </div>
      )}

      {error && (
        <p role="alert" className="note-dialog__error">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{error}</span>
        </p>
      )}

      <div className="note-dialog__actions">
        <Button type="button" variant="ghost" onClick={onClose} disabled={busy}>Cancelar</Button>
        <Button type="submit" variant="primary" disabled={busy || unchanged || (mode === "move" && !options.length)}>
          {busy && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}
          {mode === "rename" ? "Renombrar" : "Mover"}
        </Button>
      </div>
    </form>
  );
};

export const NoteOrganizeDialog: React.FC<DialogProps> = ({ mode, path, folders, onClose, onSubmit }) => (
  <ModalShell open={mode !== null} onClose={onClose} labelledBy="note-dialog-label" panelClassName="notes-switcher note-dialog w-full max-w-md rounded-2xl border border-line bg-popover shadow-2xl">
    {mode && <Form key={mode + path} mode={mode} path={path} folders={folders} onClose={onClose} onSubmit={onSubmit} />}
  </ModalShell>
);

export default NoteOrganizeDialog;
