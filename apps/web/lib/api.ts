export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message); this.name = "ApiError";
  }
}
type RequestOptions = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; body?: unknown; csrf?: string; idempotencyKey?: string; signal?: AbortSignal;
};

async function fetchResponse(path: string, options: RequestOptions): Promise<Response> {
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
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(response.status, data?.code ?? "REQUEST_FAILED", data?.message ?? "The learning service could not complete that request. Please try again.");
  }
  return response;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await fetchResponse(path, options);
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (data === null) throw new ApiError(response.status, "INVALID_RESPONSE", "The learning service returned an unreadable response. Please try again.");
  return data as T;
}

export async function requestJsonAttachment(path: string, options: RequestOptions, expectedFilename: string) {
  const response = await fetchResponse(path, options);
  const disposition = response.headers.get("Content-Disposition") ?? "";
  if (response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/json" ||
      !/^attachment(?:;|$)/i.test(disposition)) {
    throw new ApiError(response.status, "INVALID_ATTACHMENT", "The learning service did not return a JSON attachment. Preview the selection again.");
  }
  const filename = /;\s*filename="([a-zA-Z0-9_-]+\.json)"/i.exec(disposition)?.[1];
  if (filename !== expectedFilename) {
    throw new ApiError(response.status, "INVALID_ATTACHMENT", "The attachment filename differs from the requested export. Preview the selection again.");
  }
  return { filename, bytes: new Uint8Array(await response.arrayBuffer()) };
}
