import type { FinShieldRoleId } from "@/lib/storage";

export interface ApiErrorShape {
  code: string;
  message: string;
  hint: string;
}

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly hint: string;

  constructor(status: number, shape: ApiErrorShape) {
    super(shape.message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = shape.code;
    this.hint = shape.hint;
  }
}

export type SourceKind = "live" | "mock" | "mixed" | "unavailable";

export interface ApiMeta {
  source: SourceKind;
  generated_at: string;
  run_id?: string | null;
  model_version?: string | null;
  seeds: number[];
  notes: string[];
}

export interface UnwrappedResponse<T> {
  data: T | null;
  meta: ApiMeta;
}

const DEFAULT_TIMEOUT_MS = 15_000;

export async function apiFetch<T>(
  path: string,
  options: {
    role: FinShieldRoleId;
    method?: "GET" | "POST" | "PATCH";
    body?: unknown;
    signal?: AbortSignal;
    timeoutMs?: number;
  },
): Promise<UnwrappedResponse<T>> {
  const { role, method = "GET", body, signal, timeoutMs = DEFAULT_TIMEOUT_MS } = options;

  const controller = new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const onParentAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      window.clearTimeout(timer);
      throw new DOMException("The operation was aborted.", "AbortError");
    }
    signal.addEventListener("abort", onParentAbort, { once: true });
  }

  try {
    const headers: Record<string, string> = {
      "X-FinShield-Role": role,
    };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
    }

    const res = await fetch(path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    const json: unknown = await res.json().catch(() => null);

    if (!res.ok) {
      const errObj =
        json && typeof json === "object" && "error" in json
          ? (json as { error: Partial<ApiErrorShape> }).error
          : undefined;
      throw new ApiClientError(res.status, {
        code: errObj?.code ?? `HTTP_${res.status}`,
        message: errObj?.message ?? `Request failed with status ${res.status}.`,
        hint: errObj?.hint ?? "Verify role permissions and try again.",
      });
    }

    if (!json || typeof json !== "object" || !("meta" in json)) {
      throw new ApiClientError(res.status, {
        code: "MALFORMED_RESPONSE",
        message: "Server returned an unexpected response envelope.",
        hint: "Check API compatibility and retry.",
      });
    }

    const parsed = json as { data?: T | null; meta: ApiMeta };
    return {
      data: parsed.data ?? null,
      meta: parsed.meta,
    };
  } catch (err) {
    if (err instanceof ApiClientError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === "AbortError") {
      if (!timedOut && signal?.aborted) {
        // Propagate parent/TanStack Query cancellation cleanly so React Query handles remounts without retry backoff
        throw err;
      }
      throw new ApiClientError(0, {
        code: timedOut ? "REQUEST_TIMEOUT" : "REQUEST_ABORTED",
        message: timedOut
          ? "Request timed out after 15 seconds."
          : "Request was cancelled.",
        hint: timedOut
          ? "Check that the backend API is running and retry."
          : "Role or view changed before completion.",
      });
    }
    throw new ApiClientError(0, {
      code: "NETWORK_ERROR",
      message: "Unable to reach the FinShield API server.",
      hint: "Ensure the FastAPI service is running on 127.0.0.1:8000.",
    });
  } finally {
    window.clearTimeout(timer);
    if (signal) {
      signal.removeEventListener("abort", onParentAbort);
    }
  }
}
