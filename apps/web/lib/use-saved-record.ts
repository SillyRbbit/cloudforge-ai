import { useCallback, useEffect, useState } from "react";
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
