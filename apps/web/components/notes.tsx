import { useEffect, useId, useRef, useState } from "react";
import { ApiError, request } from "../lib/api";
import { useSavedRecord } from "../lib/use-saved-record";
import type { NotePractice, NoteSuggestion, SelectorAnswer, SelectorNote, SelectorNotesList } from "../lib/types";
import { PodComparisons, selectorQuestions, SourceCitation } from "./selector-evidence";

type SessionErrorHandler = (error: unknown) => Promise<boolean>;
type OpenNote = (id: string) => void;
type NoteControls = { csrf: string; onSessionError: SessionErrorHandler };
const noteLimit = 600;

function validText(text: string) {
  return !!text.trim() && Array.from(text).length <= noteLimit;
}

export function useNoteMutation(onSessionError: SessionErrorHandler) {
  const active = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  useEffect(() => () => active.current?.abort(), []);

  async function run(operation: (signal: AbortSignal) => Promise<void>) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError("");
    setConflict(false);
    try {
      await operation(controller.signal);
    } catch (reason) {
      if (!controller.signal.aborted && !await onSessionError(reason)) {
        setError(reason instanceof Error ? reason.message : "Unable to update your notes. Please try again.");
        setConflict(reason instanceof ApiError && (reason.status === 409 || reason.status === 404));
      }
    } finally {
      if (!controller.signal.aborted) setPending(false);
      active.current = null;
    }
  }
  return { pending, error, conflict, run };
}

function NoteField({ label, value, onChange, disabled }: {
  label: string; value: string; onChange: (value: string) => void; disabled: boolean;
}) {
  const length = Array.from(value).length;
  const id = useId();
  return <div className="note-field"><label htmlFor={id}><strong>{label}</strong></label>
    <textarea id={id} aria-describedby={id + "-length"} rows={3} value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)}
      aria-invalid={length > noteLimit || undefined} />
    <small id={id + "-length"}>{length} / {noteLimit} characters</small>
  </div>;
}

function LoadStatus({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div className="notice error" role="alert"><p>{error}</p>
    <button className="text-button" onClick={retry}>Try again</button></div> : <p role="status">Loading notes…</p>;
}

export function SaveTakeaway({ answer, csrf, onOpenNote, onSessionError }: NoteControls & { answer: SelectorAnswer; onOpenNote: OpenNote }) {
  const [text, setText] = useState(answer.suggested_takeaway ?? "");
  const [saved, setSaved] = useState<SelectorNote | null>(null);
  const mutation = useNoteMutation(onSessionError);

  async function accept(signal: AbortSignal) {
    const note = await request<SelectorNote>(`/exercise-results/${encodeURIComponent(answer.result_id)}/selector-questions/${answer.question}/note`, {
      method: "POST", csrf, signal, body: { text: text.trim() },
    });
    if (!signal.aborted) setSaved(note);
  }

  if (saved) return <div className="takeaway-form">
    <p role="status">Saved to My notes.</p>
    {saved.text !== text.trim() && <p className="note-copy">{saved.text}</p>}
    <button className="text-button" onClick={() => onOpenNote(saved.id)}>Open saved note</button>
  </div>;
  return <form className="takeaway-form" onSubmit={(event) => { event.preventDefault(); void mutation.run(accept); }}>
    <NoteField label="Takeaway" value={text} onChange={setText} disabled={mutation.pending} />
    <button className="button secondary" type="submit" disabled={!validText(text) || mutation.pending}>
      {mutation.pending ? "Saving…" : "Save to my notes"}
    </button>
    {mutation.error && <p role="alert" className="notice error">{mutation.error}</p>}
  </form>;
}

export function MatchingNote({ resultId, csrf, onOpenNote, onSessionError }: NoteControls & { resultId: string; onOpenNote: OpenNote }) {
  const path = `/exercise-results/${encodeURIComponent(resultId)}/note-suggestion`;
  const { data, error, retry } = useSavedRecord<NoteSuggestion>(path, onSessionError);
  const [dismissed, setDismissed] = useState(false);
  const mutation = useNoteMutation(onSessionError);
  useEffect(() => {
    if (dismissed) return;
    const refresh = () => { if (document.visibilityState === "visible") retry(); };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [retry, dismissed]);

  if (dismissed) return null;
  if (error) return <LoadStatus error={error} retry={retry} />;
  const suggestion = data?.suggestion;
  if (!suggestion) return null;
  async function dismiss(signal: AbortSignal) {
    await request<NoteSuggestion>(path + "/dismiss", { method: "POST", csrf, signal });
    if (!signal.aborted) setDismissed(true);
  }
  return <aside className="matching-note" aria-label="From your notes">
    <h2>From your notes</h2><p>{suggestion.reason}</p><blockquote className="note-copy">{suggestion.note.text}</blockquote>
    <div className="button-row">
      <button className="button secondary" disabled={mutation.pending} onClick={() => onOpenNote(suggestion.note.id)}>Open suggested note</button>
      <button className="text-button" disabled={mutation.pending} onClick={() => void mutation.run(dismiss)}>Dismiss suggestion</button>
    </div>{mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}
  </aside>;
}

type PracticeEntry = NoteControls & { onPractice: (practiceId: string) => void };

function PracticeNoteButton({ noteId, csrf, onPractice, onSessionError }: PracticeEntry & { noteId: string }) {
  const mutation = useNoteMutation(onSessionError);
  async function start(signal: AbortSignal) {
    const practice = await request<NotePractice>(`/notes/${encodeURIComponent(noteId)}/practice`, { method: "POST", csrf, signal });
    if (!signal.aborted) onPractice(practice.id);
  }
  return <><button className="button secondary" disabled={mutation.pending} onClick={() => void mutation.run(start)}>
    {mutation.pending ? "Opening practice…" : "Practice this note"}
  </button>{mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}</>;
}

export function NotesList({ onOpenNote, ...entry }: PracticeEntry & { onOpenNote: OpenNote }) {
  const { onSessionError } = entry;
  const { data, error, retry } = useSavedRecord<SelectorNotesList>("/notes", onSessionError);
  return <section className="my-notes"><div className="page-heading"><h1>My notes</h1></div>
    {!data ? <LoadStatus error={error} retry={retry} /> : data.notes.length ? <ul className="note-list">
      {data.notes.map(note => <li key={note.id} data-testid={`note-${note.id}`}>
        <h2>{selectorQuestions[note.question]}</h2>
        <p className="note-copy">{note.text}</p><div className="button-row">
          <button className="text-button" onClick={() => onOpenNote(note.id)}>Open note</button>
          <PracticeNoteButton noteId={note.id} {...entry} />
        </div>
      </li>)}
    </ul> : <p>No saved notes yet.</p>}
  </section>;
}

type DetailProps = PracticeEntry & {
  noteId: string; onList: () => void; onResult: (exercise: string, result: string) => void; onDirty: (dirty: boolean) => void;
};

export function NoteDetail(props: DetailProps) {
  const { data, error, retry } = useSavedRecord<SelectorNote>(`/notes/${encodeURIComponent(props.noteId)}`, props.onSessionError);
  return <section className="my-notes">
    <button className="text-button back-link" onClick={props.onList}>← Back to My notes</button>
    <div className="page-heading"><h1>Saved note</h1></div>
    {data ? <SavedNote {...props} initial={data} reload={retry} /> : <LoadStatus error={error} retry={retry} />}
  </section>;
}

function SavedNote({ initial, csrf, onSessionError, onList, onResult, onPractice, onDirty, reload }: DetailProps & {
  initial: SelectorNote; reload: () => void;
}) {
  const [note, setNote] = useState(initial);
  const [editing, setEditing] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [text, setText] = useState(initial.text);
  const mutation = useNoteMutation(onSessionError);
  const path = `/notes/${encodeURIComponent(note.id)}`;
  const changed = editing && text !== note.text;

  useEffect(() => {
    onDirty(changed);
    if (changed) {
      const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
      window.addEventListener("beforeunload", warn);
      return () => { window.removeEventListener("beforeunload", warn); onDirty(false); };
    }
  }, [changed, onDirty]);

  async function save(signal: AbortSignal) {
    const updated = await request<SelectorNote>(path, { method: "PATCH", csrf, signal, body: { text: text.trim(), revision: note.revision } });
    if (!signal.aborted) {
      setNote(updated); setText(updated.text); setEditing(false);
    }
  }
  async function remove(signal: AbortSignal) {
    await request<void>(path, { method: "DELETE", csrf, signal });
    if (!signal.aborted) onList();
  }

  return <>
    <h2>{selectorQuestions[note.question]}</h2>
    {editing ? <form onSubmit={event => { event.preventDefault(); void mutation.run(save); }}>
      <NoteField label="Note text" value={text} onChange={setText} disabled={mutation.pending} />
      <div className="button-row"><button className="button primary" type="submit" disabled={!changed || !validText(text) || mutation.pending}>Save changes</button>
        <button className="text-button" type="button" disabled={mutation.pending} onClick={() => { setText(note.text); setEditing(false); }}>Cancel</button></div>
    </form> : <>
      <p className="note-copy">{note.text}</p>
      {confirmDelete ? <div className="notice">
        <p>Delete this note and remove it from coach suggestions?</p>
        <div className="button-row"><button className="button secondary" disabled={mutation.pending} onClick={() => void mutation.run(remove)}>Confirm deletion</button>
          <button className="text-button" disabled={mutation.pending} onClick={() => setConfirmDelete(false)}>Cancel</button></div>
      </div> : <div className="button-row">
        <PracticeNoteButton noteId={note.id} csrf={csrf} onPractice={onPractice} onSessionError={onSessionError} />
        <button className="button secondary" onClick={() => setEditing(true)}>Edit note</button>
        <button className="text-button" onClick={() => setConfirmDelete(true)}>Delete note</button>
      </div>}
    </>}
    {mutation.error && <div className="notice error" role="alert"><p>{mutation.error}</p>
      {mutation.conflict && <button className="text-button" onClick={reload}>{changed ? "Discard edits and reload" : "Reload note"}</button>}</div>}
    <section aria-labelledby="note-evidence" className="note-evidence">
      <h2 id="note-evidence">Saved selector evidence</h2>
      <p>{note.evidence.explanation}</p><PodComparisons answer={note.evidence} />
      <SourceCitation citation={note.citation} testId="note-citation" />
      <button className="button secondary" onClick={() => onResult(note.exercise_id, note.result_id)}>Open original result</button>
    </section>
  </>;
}
