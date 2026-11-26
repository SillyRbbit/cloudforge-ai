import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, request } from "./api";

type SessionErrorHandler = (error: unknown) => Promise<boolean>;

export function useSavedRecord<T>(path: string, onSessionError: SessionErrorHandler) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [missing, setMissing] = useState(false);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setError("");
    setMissing(false);
    request<T>(path, { signal: controller.signal }).then((record) => {
      if (!controller.signal.aborted) setData(record);
    }).catch(async (reason: unknown) => {
      if (!controller.signal.aborted && !await onSessionError(reason)) {
        setMissing(reason instanceof ApiError && reason.status === 404);
        setError(reason instanceof Error ? reason.message : "Unable to open the saved record.");
      }
    });
    return () => controller.abort();
  }, [path, reload, onSessionError]);
  const retry = useCallback(() => setReload((n) => n + 1), []);
  return { data, error, missing, retry };
}

export function useSavedMutation(onSessionError: SessionErrorHandler) {
  const active = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  useEffect(() => () => active.current?.abort(), []);

  async function run(operation: (signal: AbortSignal) => Promise<void>) {
    if (active.current) return false;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError("");
    setConflict(false);
    try {
      await operation(controller.signal);
      return !controller.signal.aborted;
    } catch (reason) {
      if (!controller.signal.aborted && !await onSessionError(reason)) {
        setError(reason instanceof Error ? reason.message : "Unable to save this change. Please try again.");
        setConflict(reason instanceof ApiError && (reason.status === 409 || reason.status === 404));
      }
      return false;
    } finally {
      if (!controller.signal.aborted) setPending(false);
      active.current = null;
    }
  }
  return { pending, error, conflict, run };
}
