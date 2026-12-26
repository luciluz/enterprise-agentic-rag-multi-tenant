import { afterEach, describe, expect, it, vi } from "vitest";

import { createSseParser, streamMessage, type StreamEvent } from "@/api/sse";

const encoder = new TextEncoder();

/** Respuesta cuyo cuerpo entrega los trozos dados; como `fetch`, falla al abortar. */
function stubStream(chunks: (string | Uint8Array)[], { close = true } = {}) {
  const cancelled = vi.fn();
  const fetchMock = vi.fn<typeof fetch>(async (_url, init) => {
    const signal = init!.signal!;
    return new Response(
      new ReadableStream<Uint8Array>({
        start(controller) {
          signal.addEventListener("abort", () => controller.error(signal.reason));
          for (const chunk of chunks) {
            controller.enqueue(typeof chunk === "string" ? encoder.encode(chunk) : chunk);
          }
          if (close) controller.close();
        },
        cancel: cancelled,
      }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, cancelled };
}

function run(controller = new AbortController()) {
  const events: StreamEvent[] = [];
  const finished = streamMessage(
    "/api/x",
    { content: "hola" },
    { "X-User-Role": "vendedor" },
    (event) => events.push(event),
    controller.signal,
  );
  return { events, finished, controller };
}

const sse = (data: object) => `event: x\ndata: ${JSON.stringify(data)}\n\n`;
const DONE = sse({ type: "done" });

afterEach(() => vi.unstubAllGlobals());

describe("createSseParser", () => {
  function parse(...chunks: string[]) {
    const received: string[] = [];
    const push = createSseParser((data) => received.push(data));
    chunks.forEach(push);
    return received;
  }

  it("une varias líneas data", () => {
    expect(parse("data: a\ndata: b\ndata:c\n\n")).toEqual(["a\nb\nc"]);
  });

  it("acepta CRLF, también partido entre dos trozos", () => {
    expect(parse("data: a\r", "\ndata: b\r\n\r", "\n", "data: c\r\n\r\n")).toEqual(["a\nb", "c"]);
  });

  it("ignora comentarios, eventos sin data y eventos incompletos", () => {
    expect(parse(": ping\n\nevent: x\n\ndata: a\n\ndata: sin cerrar\n")).toEqual(["a"]);
  });
});

describe("streamMessage", () => {
  it("arma un evento partido en 3 trozos, incluso en medio de un carácter", async () => {
    const event = { type: "run.error", code: "x", message: "Falló", retryable: true };
    const bytes = encoder.encode(sse(event));
    const cut = bytes.indexOf(0xc3) + 1; // la "ó" ocupa dos bytes
    const { fetchMock } = stubStream([
      bytes.slice(0, 5),
      bytes.slice(5, cut),
      bytes.slice(cut),
      DONE,
    ]);
    const { events, finished } = run();
    await finished;
    expect(events).toEqual([event]);
    const init = fetchMock.mock.calls[0]![1]!;
    expect(init.body).toBe('{"content":"hola"}');
    expect(new Headers(init.headers).get("X-User-Role")).toBe("vendedor");
  });

  it("ignora los heartbeats y termina con done aunque la conexión siga abierta", async () => {
    const step = { type: "step.started", step: 1 };
    const { cancelled } = stubStream(
      [sse({ type: "heartbeat" }), sse(step), DONE, sse({ type: "step.started", step: 2 })],
      { close: false },
    );
    const { events, finished } = run();
    await finished;
    expect(events).toEqual([step]);
    expect(cancelled).toHaveBeenCalled();
  });

  it("falla si el stream se corta antes de done", async () => {
    stubStream([sse({ type: "step.started", step: 1 })]);
    await expect(run().finished).rejects.toMatchObject({ code: "stream_interrupted" });
  });

  it("al abortar deja de emitir y rechaza", async () => {
    stubStream([sse({ type: "step.started", step: 1 })], { close: false });
    const { events, finished, controller } = run();
    await vi.waitFor(() => expect(events).toHaveLength(1));
    controller.abort();
    await expect(finished).rejects.toMatchObject({ name: "AbortError" });
    expect(events).toHaveLength(1);
  });

  it("traduce los errores HTTP previos al stream", async () => {
    vi.stubGlobal("fetch", async () =>
      Response.json({ error: { code: "chat_unavailable", message: "Sin clave" } }, { status: 503 }),
    );
    await expect(run().finished).rejects.toMatchObject({ status: 503, code: "chat_unavailable" });
  });
});
