import type { ApiErrorBody } from "@/api/types";
import { useUiStore } from "@/stores/ui";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  /** Objeto que se envía como JSON, o `FormData` para subir archivos. */
  body?: unknown;
  /**
   * Rol del header `X-User-Role`. Por defecto, el del store. Las queries lo pasan explícito para
   * que la respuesta coincida siempre con la clave bajo la que se cachea.
   */
  role?: string;
  signal?: AbortSignal;
}

function isErrorBody(value: unknown): value is ApiErrorBody {
  const error = (value as ApiErrorBody | null)?.error;
  return typeof error?.code === "string" && typeof error.message === "string";
}

export async function toApiError(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null);
  if (isErrorBody(body)) {
    return new ApiError(response.status, body.error.code, body.error.message);
  }
  return new ApiError(
    response.status,
    "http_error",
    `El servidor respondió ${response.status}. Verificá que el backend esté levantado.`,
  );
}

async function request(path: string, options: RequestOptions, accept: string): Promise<Response> {
  const { method = "GET", body, signal } = options;
  const role = options.role ?? useUiStore.getState().role;
  const headers = new Headers({ Accept: accept });
  if (role) headers.set("X-User-Role", role);

  let payload: BodyInit | undefined;
  if (body instanceof FormData) {
    payload = body;
  } else if (body !== undefined) {
    headers.set("Content-Type", "application/json");
    payload = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(`/api${path}`, { method, headers, body: payload, signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError(0, "network_error", "No se pudo conectar con el servidor.");
  }
  if (!response.ok) throw await toApiError(response);
  return response;
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await request(path, options, "application/json");
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** Descarga un archivo; un link directo no serviría porque no envía `X-User-Role`. */
export async function apiFetchBlob(path: string, options: RequestOptions = {}): Promise<Blob> {
  return (await request(path, options, "*/*")).blob();
}
