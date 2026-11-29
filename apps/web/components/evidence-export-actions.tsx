import { useLayoutEffect, useRef, useState } from "react";
import { request, requestJsonAttachment } from "../lib/api";
import type { CriterionExportSelection, ObjectiveExportPreview, ObjectiveExportSelection } from "../lib/types";
import { useSavedMutation } from "../lib/use-saved-record";
import { CkaPortfolioEntry, readPortfolioEntry } from "./cka-portfolio-entry";

export type ExportProps = { path: string; csrf: string; onSessionError: (error: unknown) => Promise<boolean> };

export function ExportActions({ path, csrf, onSessionError, selection, filename, portfolio = false }: ExportProps & {
  selection: ObjectiveExportSelection | CriterionExportSelection; filename: string; portfolio?: boolean;
}) {
  const [preview, setPreview] = useState<ObjectiveExportPreview | null>(null);
  const [entry, setEntry] = useState<ReturnType<typeof readPortfolioEntry> | null>(null);
  const portfolioButton = useRef<HTMLButtonElement>(null);
  const [message, setMessage] = useState("");
  const action = useSavedMutation(onSessionError);
  const current = useRef(false);
  // A changed selection unmounts these actions. Ignore a late attachment even
  // between that commit and the request hook's passive abort cleanup.
  useLayoutEffect(() => {
    current.current = true;
    return () => { current.current = false; };
  }, []);

  function openPreview(mode: "json" | "portfolio") {
    void action.run(async signal => {
      setMessage("");
      setPreview(null);
      setEntry(null);
      const result = await request<ObjectiveExportPreview>(path + "/export/preview", {
        method: "POST", body: selection, csrf, signal,
      });
      if (!current.current || signal.aborted) return;
      if (mode === "portfolio") {
        setEntry(readPortfolioEntry(result.json_text));
      } else {
        setPreview(result);
        setMessage("Preview ready. Review the JSON before downloading.");
      }
    });
  }

  function download() {
    if (!preview) return;
    void action.run(async signal => {
      setMessage("");
      // Recheck the same selection and token on the server before writing a file.
      const body = { ...selection, preview_token: preview.preview_token };
      try {
        const file = await requestJsonAttachment(path + "/export/download", { method: "POST", csrf, body, signal }, filename);
        if (!current.current || signal.aborted) return;
        const expected = new TextEncoder().encode(preview.json_text);
        if (expected.length !== file.bytes.length || !expected.every((byte, i) => byte === file.bytes[i])) {
          throw new Error("The attachment differs from the preview. Preview the selection again.");
        }
        const href = URL.createObjectURL(new Blob([file.bytes], { type: "application/json" }));
        const anchor = document.createElement("a");
        anchor.href = href;
        anchor.download = file.filename;
        document.body.append(anchor);
        try {
          anchor.click();
          setMessage("Download requested.");
        } finally {
          anchor.remove();
          window.setTimeout(() => URL.revokeObjectURL(href), 1000);
        }
      } catch (error) {
        if (current.current) setPreview(null);
        throw error;
      }
    });
  }

  return <>
    <button className="button secondary" disabled={action.pending} onClick={() => openPreview("json")}>Preview JSON</button>
    {portfolio && <button ref={portfolioButton} className="button secondary" aria-haspopup="dialog" disabled={action.pending}
      onClick={() => openPreview("portfolio")}>Preview portfolio entry</button>}
    {entry && <CkaPortfolioEntry entry={entry} onDismiss={() => {
      setEntry(null);
      requestAnimationFrame(() => portfolioButton.current?.focus());
    }} />}
    <p role="status">{message}</p>
    {action.error && <p className="notice error" role="alert">{action.error}</p>}
    {preview && <>
      <pre aria-label="JSON preview" role="region" tabIndex={0}>{preview.json_text}</pre>
      <button className="button primary" disabled={action.pending} onClick={download}>Download JSON</button>
    </>}
  </>;
}
