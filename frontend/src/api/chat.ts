import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type QueryKey,
} from "@tanstack/react-query";

import { apiFetch, ApiError } from "@/api/client";
import { conversationsPath, createConversation, queryKeys, useSession } from "@/api/queries";
import { streamMessage } from "@/api/sse";
import type { AnswerFinalEvent, Message } from "@/api/types";
import { applyEvent, finishRun, newRun, setRun, updateRun, useChatStore } from "@/stores/chat";
import { isCurrentContext, useUiStore } from "@/stores/ui";

const messagesPath = (workspaceId: string, conversationId: string) =>
  `${conversationsPath(workspaceId)}/${conversationId}/messages`;

export function useMessages(conversationId: string | null) {
  const { workspaceId, role } = useSession();
  return useQuery({
    queryKey: queryKeys.messages(workspaceId, role, conversationId ?? ""),
    queryFn: ({ signal }) =>
      apiFetch<Message[]>(messagesPath(workspaceId, conversationId!), { role, signal }),
    enabled: conversationId !== null,
  });
}

/** Mensajes del turno tal como los devolverá el historial. */
function toMessages(question: string, userMessageId: string, event: AnswerFinalEvent): Message[] {
  const created_at = new Date().toISOString();
  return [
    {
      id: userMessageId,
      author: "user",
      content: question,
      status: "ok",
      created_at,
      citations: [],
      abstained: null,
      follow_up_questions: [],
      trace: [],
      usage: null,
      latency_ms: null,
      model: null,
    },
    {
      id: event.message_id,
      author: "assistant",
      content: event.answer,
      status: event.status,
      created_at,
      citations: event.citations,
      abstained: event.abstained,
      follow_up_questions: event.follow_up_questions,
      trace: event.trace,
      usage: event.usage,
      latency_ms: event.latency_ms,
      model: event.model,
    },
  ];
}

interface TurnInput {
  client: QueryClient;
  workspaceId: string;
  role: string;
  conversationId: string;
  question: string;
}

/** Ejecuta un turno de principio a fin; el resultado queda en el store y en el historial. */
async function runTurn({ client, workspaceId, role, conversationId, question }: TurnInput) {
  const run = newRun(question);
  const { controller } = run;
  const messagesKey: QueryKey = queryKeys.messages(workspaceId, role, conversationId);
  let userMessageId = "";
  setRun(conversationId, run);

  try {
    await streamMessage(
      `/api${messagesPath(workspaceId, conversationId)}`,
      { content: question },
      { "X-User-Role": role },
      (event) => {
        if (event.type === "run.started") userMessageId = event.user_message_id;
        if (event.type !== "answer.final") {
          updateRun(conversationId, controller, (r) => applyEvent(r, event, Date.now()));
          return;
        }
        const turn = toMessages(question, userMessageId, event);
        client.setQueryData<Message[]>(messagesKey, (old = []) => [
          ...old.filter((m) => turn.every((t) => t.id !== m.id)),
          ...turn,
        ]);
        finishRun(conversationId, event.message_id);
      },
      controller.signal,
    );
  } catch (error) {
    // Sin efecto si el turno ya cerró (respuesta recibida, detenido o descartado).
    updateRun(conversationId, controller, (r) => ({
      ...r,
      status: "error",
      retry: null,
      error:
        error instanceof ApiError
          ? {
              code: error.code,
              message: error.message,
              retryable: error.status === 0 || error.status >= 500,
            }
          : {
              code: "internal_error",
              message: "Ocurrió un error inesperado.",
              retryable: true,
            },
    }));
  } finally {
    void client.invalidateQueries({ queryKey: messagesKey });
    // El título y el orden de la lista cambian con cada mensaje.
    void client.invalidateQueries({ queryKey: queryKeys.conversations(workspaceId, role) });
  }
}

/** Envía una pregunta; si no hay conversación abierta, primero la crea. */
export function useSendMessage(conversationId: string | null) {
  const { workspaceId, role } = useSession();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (text: string) => {
      const question = text.trim();
      if (!question) return;
      let target = conversationId;
      if (target === null) {
        target = (await createConversation(workspaceId, role)).id;
        // Si mientras tanto cambió el contexto, la pregunta ya no corresponde.
        if (
          !isCurrentContext(workspaceId, role) ||
          useUiStore.getState().activeConversationId !== null
        ) {
          return;
        }
        client.setQueryData<Message[]>(queryKeys.messages(workspaceId, role, target), []);
      } else if (useChatStore.getState().runs[target]?.status === "running") {
        return;
      }
      void runTurn({ client, workspaceId, role, conversationId: target, question });
      if (conversationId === null) useUiStore.getState().setActiveConversation(target);
    },
  });
}
