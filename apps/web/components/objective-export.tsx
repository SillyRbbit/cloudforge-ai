import { useLayoutEffect, useRef, useState } from "react";
import { request, requestJsonAttachment } from "../lib/api";
import type { ObjectiveEvidence, ObjectiveExportDownload, ObjectiveExportPreview, ObjectiveExportSelection } from "../lib/types";
import { useSavedMutation } from "../lib/use-saved-record";

type EvidenceItem = ObjectiveEvidence["items"][number];
type ExportProps = { path: string; csrf: string; onSessionError: (error: unknown) => Promise<boolean> };

function itemLabel(item: EvidenceItem) {
  return [item.title, item.exposure, item.at && new Date(item.at).toLocaleString()].filter(Boolean).join(" · ");
}

function PreviewActions({ path, csrf, onSessionError, selection }: ExportProps & { selection: ObjectiveExportSelection }) {
  const [preview, setPreview] = useState<ObjectiveExportPreview | null>(null);
  const [message, setMessage] = useState("");
  const action = useSavedMutation(onSessionError);
  const current = useRef(false);
  // A changed selection unmounts these actions. Ignore a late attachment even
  // between that commit and the request hook's passive abort cleanup.
  useLayoutEffect(() => {
    current.current = true;
    return () => { current.current = false; };
  }, []);

  function openPreview() {
    void action.run(async signal => {
      setMessage("");
      setPreview(null);
      const result = await request<ObjectiveExportPreview>(path + "/export/preview", {
        method: "POST", body: selection, csrf, signal,
      });
      if (current.current && !signal.aborted) {
        setPreview(result);
        setMessage("Preview ready. Review the JSON before downloading.");
      }
    });
  }

  function download() {
    if (!preview) return;
    void action.run(async signal => {
      setMessage("");
      // Recheck the same pair and token on the server before writing a file.
      const body: ObjectiveExportDownload = { ...selection, preview_token: preview.preview_token };
      try {
        const file = await requestJsonAttachment(path + "/export/download", { method: "POST", csrf, body, signal });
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
    <button className="button secondary" disabled={action.pending} onClick={openPreview}>Preview JSON</button>
    <p role="status">{message}</p>
    {action.error && <p className="notice error" role="alert">{action.error}</p>}
    {preview && <>
      <pre aria-label="JSON preview" role="region" tabIndex={0}>{preview.json_text}</pre>
      <button className="button primary" disabled={action.pending} onClick={download}>Download JSON</button>
    </>}
  </>;
}

export function EvidenceExport({ items, ...props }: ExportProps & { items: EvidenceItem[] }) {
  const [missId, setMissId] = useState("");
  const [resolutionId, setResolutionId] = useState("");
  const met = new Map(items.filter(item => item.kind === "timed_live" && item.finding === "met" && item.href)
    .map(item => [item.href, item]));
  const misses = items.filter(item => item.kind === "timed_live" && item.finding === "miss" &&
    item.href && item.resolved_by && met.has(item.resolved_by.href));
  const options = misses.map(item => ({ id: item.id, label: itemLabel(item) }));
  const labels = new Set<string>();
  const duplicates = new Set<string>();
  for (const { label } of options) {
    if (labels.has(label)) duplicates.add(label);
    labels.add(label);
  }
  const miss = misses.find(item => item.id === missId);
  const resolution = miss?.resolved_by && met.get(miss.resolved_by.href);
  const exact = resolution && resolution.id === resolutionId;

  return <section className="evidence-export" aria-labelledby="export-timed-evidence">
    <h2 id="export-timed-evidence">Export timed evidence</h2>
    {!misses.length ? <p>A timed miss and its recorded resolving result are needed for an export.</p> : <>
      <p>Choose two saved findings to include in a JSON file.</p>
      <label>Original timed miss
        <select value={miss?.id ?? ""} onChange={event => { setMissId(event.target.value); setResolutionId(""); }}>
          <option value="">Choose a miss</option>
          {options.map(({ id, label }) => <option key={id} value={id}>
            {duplicates.has(label) ? label + " · " + id : label}
          </option>)}
        </select>
      </label>
      {miss && <p>{miss.detail}</p>}
      <label>Recorded resolving result
        <select disabled={!resolution} value={exact ? resolution.id : ""} onChange={event => setResolutionId(event.target.value)}>
          <option value="">Choose the resolving result</option>
          {resolution && <option value={resolution.id}>{itemLabel(resolution)}</option>}
        </select>
      </label>
      {exact && <p>{resolution.detail}</p>}
      {miss && exact ? <PreviewActions key={JSON.stringify([miss.id, resolution.id, props.csrf])}
        {...props} selection={{ miss_id: miss.id, resolution_id: resolution.id }} />
        : <button className="button secondary" disabled>Preview JSON</button>}
    </>}
  </section>;
}
