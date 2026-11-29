"use client";

import { useEffect, useRef, useState } from "react";
import styles from "./cka-snapshot.module.css";

const labs = [
  { id: "third-replica", lesson: "cka-component-triage", objective: "troubleshooting-02", cases: 2,
    title: "Why didn’t the third replica start?",
    ticket: "I scaled the inventory API from two replicas to three. The API accepted the change, but only two replicas are Ready." },
  { id: "pod-startup", lesson: "cka-extension-interfaces", objective: "cluster-07", cases: 3,
    title: "The Pod was scheduled. What blocked startup?",
    ticket: "The inventory Pod was assigned to worker-1, but its application container has not started." },
  { id: "nodeport-local", lesson: "cka-service-selectors", objective: "networking-03", cases: 2,
    title: "Why does this NodePort work on only one node?",
    ticket: "The inventory API responds through worker-a, but the external check against worker-b fails." },
  { id: "volume-reclaim", lesson: "cka-storage", objective: "storage-02", cases: 2,
    title: "The PVC is gone. What happened to the backing volume?",
    ticket: "The inventory-data PVC was deleted after its last consumer stopped. Can I close the storage cleanup ticket?" },
  { id: "node-heartbeats", lesson: "cka-node-triage", objective: "troubleshooting-01", cases: 2,
    title: "Why is this worker NotReady?",
    ticket: "The inventory worker shows NotReady. What failed, and how will I know it recovered?" },
  { id: "cpu-samples", lesson: "cka-resource-metrics", objective: "troubleshooting-03", cases: 2,
    title: "Which workload accounts for the worker’s CPU increase?",
    ticket: "CPU on the inventory worker rose between two observations. Which workload accounts for the measured increase?" },
];

export function SnapshotEntry({ surface, id }: { surface: "lesson" | "objective"; id: string }) {
  const lab = labs.find(item => item[surface] === id);
  return lab ? <Preview key={lab.id} lab={lab} surface={surface} /> : null;
}

function Preview({ lab, surface }: { lab: typeof labs[number]; surface: "lesson" | "objective" }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [copyStatus, setCopyStatus] = useState("");
  const marker = surface + "/" + lab.id;
  const titleId = "preview-" + lab.id;
  const command = "python3 labs/cka-local/" + lab.id + "/exercise.py";

  useEffect(() => {
    function sync() {
      const panel = dialog.current;
      if (!panel) return;
      if (window.history.state?.ckaSnapshot === marker) {
        if (!panel.open) panel.showModal();
      } else if (panel.open) {
        panel.close();
        trigger.current?.focus({ preventScroll: true });
      }
    }
    sync();
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [marker]);

  function open() {
    setCopyStatus("");
    // Preserve the exact course URL. Back dismisses the preview without
    // invoking the hash router, which reloads account and assessment state.
    window.history.pushState({ ckaSnapshot: marker }, "");
    dialog.current?.showModal();
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setCopyStatus("Command copied.");
    } catch {
      setCopyStatus("Select the command above and copy it manually.");
    }
  }

  return <div className={surface === "lesson" ? "lesson-exercise" : "objective-exercise"}>
    <div><p className="eyebrow">snapshot exercise · {lab.cases} cases</p><strong>{lab.title}</strong></div>
    <button type="button" className="text-button" aria-haspopup="dialog" ref={trigger} onClick={open}>
      Practice this CKA objective<span className="sr-only"> · {lab.title}</span>
    </button>
    <dialog className={styles.preview} ref={dialog} aria-labelledby={titleId}
      onCancel={event => { event.preventDefault(); window.history.back(); }}>
      <p className="eyebrow">snapshot exercise · {lab.cases} cases</p>
      <h2 id={titleId}>{lab.title}</h2>
      <p>{lab.ticket}</p>
      <p>On your Mac, open Terminal in the CloudForge AI repository root (the folder containing <code>labs/</code>). Run this command and choose a case.</p>
      <code className={styles.command}>{command}</code>
      <div className="button-row">
        <button type="button" className="button secondary" onClick={copy}>Copy command</button>
        <a href={"/api/v1/cka/snapshots/" + lab.id + "/walkthrough"} target="_blank" rel="noopener noreferrer">Read the walkthrough<span className="sr-only"> (opens in a new tab)</span></a>
      </div>
      <span role="status" className="teal-text">{copyStatus}</span>
      <p className="small-note">Practice uses fictional snapshots. Your choices and results stay in the terminal session.</p>
      <button type="button" className="text-button" onClick={() => window.history.back()}>Back to {surface === "lesson" ? "lesson" : "objective map"}</button>
    </dialog>
  </div>;
}
