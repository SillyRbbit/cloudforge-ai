export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message); this.name = "ApiError";
  }
}
export async function request<T>(path: string, options: {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; body?: unknown; csrf?: string; idempotencyKey?: string; signal?: AbortSignal;
} = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.csrf) headers["X-CSRF-Token"] = options.csrf;
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method: options.method ?? "GET", headers, credentials: "same-origin", cache: "no-store",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal ? AbortSignal.any([options.signal, AbortSignal.timeout(20000)]) : AbortSignal.timeout(20000)
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "CONNECTION_FAILED", "The learning service could not be reached. Check that it is running, then try again.");
  }
  if (response.status === 204 && options.method === "DELETE") return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, data?.code ?? "REQUEST_FAILED", data?.message ?? "The learning service could not complete that request. Please try again.");
  if (data === null) throw new ApiError(response.status, "INVALID_RESPONSE", "The learning service returned an unreadable response. Please try again.");
  return data as T;
}
