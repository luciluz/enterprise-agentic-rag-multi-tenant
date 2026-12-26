import { QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient } from "@/api/queries";
import type { AgentEvent, AnswerFinalEvent, Message, Workspace } from "@/api/types";
import { ChatView } from "@/components/chat/ChatView";
import { TooltipProvider } from "@/components/ui/tooltip";
import { discardRuns } from "@/stores/chat";
import { useUiStore } from "@/stores/ui";

const QUESTION = "¿Cuál es el plazo?";
const role = { key: "vendedor", label: "Vendedor", rank: 1, can_manage_kb: false, color: "#000" };
const workspace: Workspace = {
  id: "ws-1",
  slug: "ws",
  name: "Distribuidora",
  description: "",
  industry: "",
  accent_color: "#0f766e",
  is_demo: true,
  roles: [role],
  suggested_questions: [{ role: "vendedor", tag: "codigo", text: QUESTION }],
};

const STARTED: AgentEvent = {
  type: "run.started",
  run_id: "r",
  conversation_id: "conv-1",
  user_message_id: "user-1",
};
const FINAL: AnswerFinalEvent = {
  type: "answer.final",
  message_id: "answer-1",
  answer: "Son **10 días** [1].",
  citations: [
    {
      marker: 1,
      chunk_id: 551,
      document_id: "doc-1",
      document_slug: "devoluciones",
      document_title: "Devoluciones",
      category: "logistica",
      confidentiality: "internal",
      page_start: 2,
      page_end: 2,
      section_title: "2.1 Plazos",
      snippet: "",
      quote: "10 días corridos",
      quote_verified: true,
    },
  ],
  abstained: false,
  status: "ok",
  follow_up_questions: ["¿Y los frescos?"],
  usage: { prompt: 1000, output: 50, thoughts: 10 },
  latency_ms: 6200,
  model: "modelo-x",
  trace: [
    {
      step: 1,
      llm_latency_ms: 900,
      usage: { prompt: 1000, output: 50, thoughts: 10 },
      rate_limit_wait_s: 0,
      retries: 0,
      tools: [
        {
          call_id: "c1",
          tool: "search_knowledge_base",
          args: { query: "plazo" },
          ok: true,
          summary: "6 fragmentos",
          latency_ms: 120,
          error: null,
          hint: null,
          result_count: 6,
          chunk_ids: [551],
        },
      ],
    },
  ],
};

let history: Message[];
let stream: { send: (event: AgentEvent) => Promise<void>; signal: AbortSignal };
let sent: string[];

const fetchMock = vi.fn<typeof fetch>(async (url, init) => {
  if (String(url).endsWith("/messages") && init?.method === "POST") {
    const { content } = JSON.parse(String(init.body)) as { content: string };
    sent.push(content);
    const signal = init.signal!;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        signal.addEventListener("abort", () => controller.error(signal.reason));
        stream = {
          signal,
          send: (event) =>
            act(async () => {
              controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`));
              await new Promise((resolve) => setTimeout(resolve, 5));
            }),
        };
      },
    });
    return new Response(body);
  }
  if (String(url).endsWith("/messages")) return Response.json(history);
  if (init?.method === "POST") return Response.json({ id: "conv-1", title: "Nueva" });
  return Response.json([]);
});

/** Como `AppShell`: la vista se remonta al cambiar de conversación. */
function Shell() {
  const conversationId = useUiStore((s) => s.activeConversationId);
  return <ChatView key={conversationId} workspace={workspace} role={role} />;
}

function renderChat() {
  render(
    <StrictMode>
      <QueryClientProvider client={createQueryClient()}>
        <TooltipProvider>
          <Shell />
        </TooltipProvider>
      </QueryClientProvider>
    </StrictMode>,
  );
}

async function startFromSuggestion() {
  const user = userEvent.setup();
  renderChat();
  await user.click(screen.getByRole("button", { name: new RegExp("plazo") }));
  await screen.findByRole("button", { name: "Detener" });
  await stream.send(STARTED);
  return user;
}

beforeEach(() => {
  history = [];
  sent = [];
  vi.stubGlobal("fetch", fetchMock);
  useUiStore.setState({
    workspaceId: "ws-1",
    role: "vendedor",
    activeConversationId: null,
    inspector: null,
  });
});

afterEach(() => {
  discardRuns();
  vi.unstubAllGlobals();
});

const persisted = (): Message[] => {
  const { type: _type, message_id, answer, ...rest } = FINAL;
  const base = { created_at: "2026-01-01T00:00:00Z" };
  return [
    {
      ...base,
      id: "user-1",
      author: "user",
      content: QUESTION,
      status: "ok",
      citations: [],
      abstained: null,
      follow_up_questions: [],
      trace: [],
      usage: null,
      latency_ms: null,
      model: null,
    },
    { ...base, ...rest, id: message_id, author: "assistant", content: answer },
  ];
};

describe("ChatView", () => {
  it("envía la pregunta sugerida, muestra la actividad y revela la respuesta", async () => {
    const user = await startFromSuggestion();
    expect(sent).toEqual([QUESTION]);
    expect(useUiStore.getState().activeConversationId).toBe("conv-1");

    await stream.send({
      type: "tool.started",
      call_id: "c1",
      tool: "search_knowledge_base",
      label: "Buscando en toda la base: «plazo»",
      args: {},
    });
    expect(screen.getByText("Buscando en toda la base: «plazo»")).toBeTruthy();
    expect(screen.getByLabelText("En curso")).toBeTruthy();

    history = persisted();
    await stream.send(FINAL);
    await stream.send({ type: "done" });
    // La etiqueta reconstruida desde la traza es la misma que se vio en vivo.
    expect(screen.getByText("Buscando en toda la base: «plazo»")).toBeTruthy();
    expect(screen.getAllByText(QUESTION)).toHaveLength(1);
    expect(document.querySelector(".reveal")).toBeTruthy();

    await user.click(screen.getByText("días"));
    expect(document.querySelector(".reveal")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Ver la fuente 1: Devoluciones" }));
    expect(useUiStore.getState().inspector).toEqual({
      documentId: "doc-1",
      chunkId: 551,
      quote: "10 días corridos",
    });

    await user.click(screen.getByRole("button", { name: "¿Y los frescos?" }));
    await waitFor(() => expect(sent).toEqual([QUESTION, "¿Y los frescos?"]));
  });

  it("muestra el historial sin animación, con citas y traza", async () => {
    history = persisted();
    useUiStore.setState({ activeConversationId: "conv-1" });
    renderChat();
    expect(await screen.findByText("10 días")).toBeTruthy();
    expect(document.querySelector(".reveal")).toBeNull();
    expect(screen.getByRole("button", { name: /Ver la fuente 1/ })).toBeTruthy();
    expect(screen.getByText(/Ver traza del agente \(1 paso, 6,2 s\)/)).toBeTruthy();
  });

  it("muestra la cuenta regresiva de los reintentos", async () => {
    await startFromSuggestion();
    await stream.send({ type: "llm.retry", attempt: 1, wait_s: 18, reason: "Límite alcanzado" });
    expect(screen.getByText("reintentando en 18 s…")).toBeTruthy();
    await stream.send({ type: "step.started", step: 2 });
    expect(screen.queryByText(/reintentando/)).toBeNull();
  });

  it("explica la cuota agotada y no ofrece reintentar", async () => {
    await startFromSuggestion();
    await stream.send({
      type: "run.error",
      code: "quota_exhausted",
      message: "Se agotó la cuota diaria del modelo.",
      retryable: false,
    });
    expect(screen.getByRole("alert").textContent).toContain("GEMINI_CHAT_MODEL");
    expect(screen.queryByRole("button", { name: "Reintentar" })).toBeNull();
  });

  it("detiene el turno, corta la conexión y permite reintentar", async () => {
    const user = await startFromSuggestion();
    history = persisted().slice(0, 1);
    const { signal } = stream;
    await user.click(screen.getByRole("button", { name: "Detener" }));
    expect(signal.aborted).toBe(true);
    expect(screen.getByText("Detuviste la respuesta")).toBeTruthy();
    expect(screen.getAllByText(QUESTION)).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(sent).toHaveLength(2));
  });

  it("Enter envía y Shift+Enter agrega una línea", async () => {
    const user = userEvent.setup();
    renderChat();
    await user.type(screen.getByLabelText("Tu consulta"), "uno{Shift>}{Enter}{/Shift}dos{Enter}");
    await waitFor(() => expect(sent).toEqual(["uno\ndos"]));
  });
});
