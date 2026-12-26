import { create } from "zustand";

import type { StreamEvent } from "@/api/sse";
import type { Message } from "@/api/types";
import { SUBMIT_TOOL, type ActivityItem } from "@/lib/activity";

export interface RunFailure {
  code: string;
  message: string;
  retryable: boolean;
}

/** Turno en curso, o el último si terminó sin respuesta (detenido o con error). */
export interface ChatRun {
  question: string;
  /** Id con el que se persistió la pregunta; `null` hasta `run.started`. */
  userMessageId: string | null;
  status: "running" | "stopped" | "error";
  activity: ActivityItem[];
  /** Qué hace el agente entre una herramienta y otra. */
  phase: string;
  retry: { reason: string; until: number } | null;
  error: RunFailure | null;
  controller: AbortController;
}

export function newRun(question: string): ChatRun {
  return {
    question,
    userMessageId: null,
    status: "running",
    activity: [],
    phase: "Analizando la consulta…",
    retry: null,
    error: null,
    controller: new AbortController(),
  };
}

/** Aplica un evento del agente. `answer.final` no pasa por acá: cierra el turno. */
export function applyEvent(run: ChatRun, event: StreamEvent, now: number): ChatRun {
  switch (event.type) {
    case "run.started":
      return { ...run, userMessageId: event.user_message_id };
    case "step.started":
      return {
        ...run,
        retry: null,
        phase: event.step === 1 ? "Analizando la consulta…" : "Evaluando los resultados…",
      };
    case "tool.started":
      if (event.tool === SUBMIT_TOOL) return { ...run, retry: null, phase: event.label };
      return {
        ...run,
        retry: null,
        activity: [
          ...run.activity,
          { id: event.call_id, label: event.label, state: "running", summary: null },
        ],
      };
    case "tool.finished":
      return {
        ...run,
        activity: run.activity.map((item) =>
          item.id === event.call_id && item.state === "running"
            ? { ...item, state: event.ok ? "ok" : "failed", summary: event.summary }
            : item,
        ),
      };
    case "llm.retry":
      return { ...run, retry: { reason: event.reason, until: now + event.wait_s * 1000 } };
    case "run.error":
      return {
        ...run,
        status: "error",
        retry: null,
        error: { code: event.code, message: event.message, retryable: event.retryable },
      };
    default:
      return run;
  }
}

interface ChatState {
  /** Turnos por conversación. Viven fuera de `ChatView` para sobrevivir a la navegación. */
  runs: Record<string, ChatRun>;
  /** Respuesta recién llegada, que se muestra con el revelado progresivo. */
  revealId: string | null;
}

export const useChatStore = create<ChatState>()(() => ({ runs: {}, revealId: null }));

export function setRun(conversationId: string, run: ChatRun): void {
  useChatStore.setState((s) => ({ runs: { ...s.runs, [conversationId]: run } }));
}

/** Modifica el turno solo si sigue siendo el de `controller` y está en curso. */
export function updateRun(
  conversationId: string,
  controller: AbortController,
  update: (run: ChatRun) => ChatRun,
): void {
  const run = useChatStore.getState().runs[conversationId];
  if (run?.controller === controller && run.status === "running") {
    setRun(conversationId, update(run));
  }
}

/** Cierra el turno con su respuesta, que ya tiene que estar en el historial. */
export function finishRun(conversationId: string, revealId: string): void {
  useChatStore.setState((s) => {
    const { [conversationId]: _finished, ...runs } = s.runs;
    return { runs, revealId };
  });
}

export function stopRun(conversationId: string): void {
  const run = useChatStore.getState().runs[conversationId];
  if (run?.status !== "running") return;
  setRun(conversationId, { ...run, status: "stopped", retry: null });
  run.controller.abort();
}

/** Corta y olvida todos los turnos: pertenecen al workspace y rol que se abandonan. */
export function discardRuns(): void {
  const { runs } = useChatStore.getState();
  useChatStore.setState({ runs: {}, revealId: null });
  for (const run of Object.values(runs)) run.controller.abort();
}

export interface Turn {
  key: string;
  question: string;
  reply: Message | null;
  run: ChatRun | null;
}

/** Agrupa el historial en turnos y agrega el que está en curso, sin repetir su pregunta. */
export function buildTurns(messages: Message[], run: ChatRun | null): Turn[] {
  let history = messages;
  if (run) {
    const last = messages.at(-1);
    let cut = messages.findIndex((m) => m.id === run.userMessageId);
    // Se detuvo antes de `run.started`, pero la pregunta pudo llegar a guardarse.
    if (
      cut < 0 &&
      run.status !== "running" &&
      last?.author === "user" &&
      last.content === run.question
    ) {
      cut = messages.length - 1;
    }
    if (cut >= 0) history = messages.slice(0, cut);
  }

  const turns: Turn[] = [];
  for (const message of history) {
    const open = turns.at(-1);
    if (message.author === "user") {
      turns.push({ key: message.id, question: message.content, reply: null, run: null });
    } else if (open && !open.reply) {
      open.reply = message;
    }
  }
  if (run) turns.push({ key: "run", question: run.question, reply: null, run });
  return turns;
}
