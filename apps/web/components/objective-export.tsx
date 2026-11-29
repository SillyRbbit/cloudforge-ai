import { useState } from "react";
import type { ObjectiveEvidence } from "../lib/types";
import { ExportActions, type ExportProps } from "./evidence-export-actions";

type EvidenceItem = ObjectiveEvidence["items"][number];

function itemLabel(item: EvidenceItem) {
  return [item.title, item.exposure, item.at && new Date(item.at).toLocaleString()].filter(Boolean).join(" · ");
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
      <p>Choose a saved pair to preview a portfolio entry or export its evidence.</p>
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
      {miss && exact ? <ExportActions portfolio filename="cloudforge-cka-evidence-v1.json" key={JSON.stringify([props.path, miss.id, resolution.id, props.csrf])}
        {...props} selection={{ miss_id: miss.id, resolution_id: resolution.id }} />
        : <><button className="button secondary" disabled>Preview JSON</button>
          <button className="button secondary" disabled>Preview portfolio entry</button></>}
    </>}
  </section>;
}
