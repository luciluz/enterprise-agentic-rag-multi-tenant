import { ApiError, toApiError } from "@/api/client";
import type { AgentEvent } from "@/api/types";

/** Eventos con contenido; `heartbeat` y `done` los consume el cliente. */
export type StreamEvent = Exclude<AgentEvent, { type: "heartbeat" } | { type: "done" }>;

/**
 * Parser incremental de Server-Sent Events. Recibe el texto en trozos arbitrarios y llama a
 * `onData` con el contenido de cada evento completo (las líneas `data:` unidas con `\n`).
 */
export function createSseParser(onData: (data: string) => void): (text: string) => void {
  let buffer = "";
  let data: string[] = [];

  function handleLine(line: string) {
    if (line === "") {
      if (data.length > 0) onData(data.join("\n"));
      data = [];
      return;
    }
    // El JSON ya incluye `type`, así que alcanza con `data:`; el resto de los campos se ignora.
    if (line.startsWith("data:")) data.push(line.slice(line[5] === " " ? 6 : 5));
    else if (line === "data") data.push("");
  }

  return (text) => {
    buffer += text;
    let start = 0;
    for (;;) {
      const match = /\r\n|\n|\r/.exec(buffer.slice(start));
      if (!match) break;
      const end = start + match.index;
      // Un `\r` al final puede ser la primera mitad de un `\r\n` partido entre dos trozos.
      if (match[0] === "\r" && end === buffer.length - 1) break;
      handleLine(buffer.slice(start, end));
      start = end + match[0].length;
    }
    buffer = buffer.slice(start);
  };
}

const interrupted = () =>
  new ApiError(0, "stream_interrupted", "Se cortó la conexión antes de recibir la respuesta.");

/**
 * Envía un mensaje y entrega los eventos del agente a medida que llegan. Termina con `done`; si el
 * stream se corta antes, falla con `ApiError`. Al abortar `signal`, rechaza con el motivo.
 */
export async function streamMessage(
  url: string,
  body: unknown,
  headers: Record<string, string>,
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { ...headers, Accept: "text/event-stream", "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new ApiError(0, "network_error", "No se pudo conectar con el servidor.");
  }
  if (!response.ok) throw await toApiError(response);
  if (!response.body) throw interrupted();

  let done = false;
  const push = createSseParser((data) => {
    if (done || signal.aborted) return;
    const event = JSON.parse(data) as AgentEvent;
    if (event.type === "done") done = true;
    else if (event.type !== "heartbeat") onEvent(event);
  });

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  try {
    while (!done) {
      const chunk = await reader.read().catch((error: unknown) => {
        throw signal.aborted ? error : interrupted();
      });
      signal.throwIfAborted();
      if (chunk.done) throw interrupted();
      push(decoder.decode(chunk.value, { stream: true }));
    }
  } finally {
    // Libera la conexión; si el stream ya falló, no hay nada que cancelar.
    void reader.cancel().catch(() => {});
  }
}
