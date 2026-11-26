"use client";

import { createContext, useContext, useEffect, useRef, type RefObject } from "react";

export type SaveCourseDraft = () => Promise<boolean>;
export const CourseDraftContext = createContext<RefObject<SaveCourseDraft | null> | null>(null);

// Let the mounted editor perform its usual revision-checked save before navigation.
export function useCourseDraftSave(save: SaveCourseDraft | null) {
  const registry = useContext(CourseDraftContext);
  useEffect(() => {
    if (!registry || !save) return;
    registry.current = save;
    return () => { if (registry.current === save) registry.current = null; };
  }, [registry, save]);
}

export function SwitchDialog({ saving, error, canSave, onSave, onStay }: {
  saving: boolean; error: string; canSave: boolean; onSave: () => void; onStay: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => { dialog?.close(); };
  }, []);
  return <dialog className="switch-dialog" ref={ref} aria-labelledby="switch-title"
    onCancel={event => { event.preventDefault(); if (!saving) onStay(); }}>
    <h2 id="switch-title">Save before switching courses?</h2>
    <p>{canSave ? "Save your edits to this course before leaving." : "Return to your editor to finish or resolve the current save."}</p>
    {error && <p role="alert">{error}</p>}
    <div className="button-row"><button className="button secondary" disabled={saving} onClick={onStay} autoFocus>Stay here</button>
      <button className="button primary" disabled={!canSave || saving} onClick={onSave}>{saving ? "Saving…" : "Save and switch"}</button></div>
  </dialog>;
}
