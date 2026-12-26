import { useLayoutEffect, useRef } from "react";

import { MessageBubble, QuestionBubble, TurnNotice } from "@/components/chat/MessageBubble";
import { ToolActivity } from "@/components/chat/ToolActivity";
import type { ChatRun, RunFailure, Turn } from "@/stores/chat";

/** Qué puede hacer el usuario ante cada error, además de reintentar. */
const ERROR_HINTS: Record<string, string> = {
  quota_exhausted:
    "La cuota gratuita se renueva a la medianoche del Pacífico. Para seguir ahora, quien " +
    "administra el servidor puede configurar otro modelo en GEMINI_CHAT_MODEL.",
  stream_interrupted: "Si la respuesta llegó a completarse, va a aparecer al recargar la página.",
};

function errorTitle(error: RunFailure): string {
  return error.code === "quota_exhausted" ? "Cuota diaria agotada" : "No se pudo responder";
}

function RunView({ run, onRetry }: { run: ChatRun; onRetry: () => void }) {
  return (
    <div className="flex flex-col gap-3">
      <ToolActivity items={run.activity} run={run} />
      {run.status === "stopped" && (
        <TurnNotice tone="neutral" title="Detuviste la respuesta" onRetry={onRetry} />
      )}
      {run.error && (
        <TurnNotice
          title={errorTitle(run.error)}
          onRetry={run.error.retryable ? onRetry : undefined}
        >
          <p>{run.error.message}</p>
          {ERROR_HINTS[run.error.code] && <p>{ERROR_HINTS[run.error.code]}</p>}
        </TurnNotice>
      )}
    </div>
  );
}

export function MessageList({ turns, onSend }: { turns: Turn[]; onSend: (text: string) => void }) {
  const lastTurn = useRef<HTMLLIElement>(null);
  // La última pregunta queda arriba y su turno ocupa al menos toda la vista: la respuesta crece
  // hacia abajo sin mover lo que ya se está leyendo.
  useLayoutEffect(() => {
    lastTurn.current?.scrollIntoView({ block: "start" });
  }, [turns.length]);

  return (
    <div
      role="log"
      aria-label="Conversación"
      className="h-full overflow-y-auto [container-type:size]"
    >
      <ol className="mx-auto max-w-3xl px-6">
        {turns.map((turn, i) => {
          const isLast = i === turns.length - 1;
          const retry = () => onSend(turn.question);
          return (
            <li
              key={turn.key}
              ref={isLast ? lastTurn : undefined}
              className={`flex flex-col gap-4 py-6 ${isLast ? "min-h-[100cqh]" : ""}`}
            >
              <QuestionBubble text={turn.question} />
              {turn.run ? (
                <RunView run={turn.run} onRetry={retry} />
              ) : turn.reply ? (
                <MessageBubble
                  message={turn.reply}
                  onFollowUp={isLast ? onSend : undefined}
                  onRetry={isLast ? retry : undefined}
                />
              ) : (
                <TurnNotice
                  tone="neutral"
                  title="Esta consulta quedó sin respuesta"
                  onRetry={isLast ? retry : undefined}
                />
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
