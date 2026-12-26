import { CircleAlert, RotateCcw, ShieldAlert } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";

import type { Message } from "@/api/types";
import { AgentTrace } from "@/components/chat/AgentTrace";
import { ProgressiveText } from "@/components/chat/ProgressiveText";
import { ToolActivity } from "@/components/chat/ToolActivity";
import { Button } from "@/components/ui/button";
import { activityFromTrace } from "@/lib/activity";
import { cn } from "@/lib/cn";
import { useChatStore } from "@/stores/chat";

export function QuestionBubble({ text }: { text: string }) {
  return (
    <div className="max-w-[85%] self-end rounded-2xl rounded-br-sm bg-muted px-4 py-2 text-sm break-words whitespace-pre-wrap">
      {text}
    </div>
  );
}

/** Aviso de un turno que terminó sin respuesta. */
export function TurnNotice({
  tone = "error",
  title,
  children,
  onRetry,
}: {
  tone?: "error" | "neutral";
  title: string;
  children?: ReactNode;
  onRetry?: () => void;
}) {
  return (
    <div
      role={tone === "error" ? "alert" : undefined}
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border px-4 py-3 text-sm",
        tone === "error" && "border-destructive/50",
      )}
    >
      <CircleAlert
        className={cn(
          "size-4 shrink-0 text-muted-foreground",
          tone === "error" && "text-destructive",
        )}
      />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{title}</p>
        {children && <div className="text-muted-foreground">{children}</div>}
      </div>
      {onRetry && (
        <Button variant="outline" size="sm" onClick={onRetry}>
          <RotateCcw />
          Reintentar
        </Button>
      )}
    </div>
  );
}

const prefersReducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Respuesta del agente. La recién llegada se revela de a poco; las del historial, no. */
export function MessageBubble({
  message,
  onFollowUp,
  onRetry,
}: {
  message: Message;
  /** Ausente en los turnos anteriores, que no ofrecen repreguntas. */
  onFollowUp?: (question: string) => void;
  onRetry?: () => void;
}) {
  const [revealing, setRevealing] = useState(
    () => useChatStore.getState().revealId === message.id && !prefersReducedMotion(),
  );
  const finishReveal = useCallback(() => setRevealing(false), []);
  useEffect(() => {
    // Se anima una sola vez, aunque se vuelva a montar.
    if (useChatStore.getState().revealId === message.id) useChatStore.setState({ revealId: null });
  }, [message.id]);

  const abstained = message.abstained === true;
  // Reserva el lugar de lo que aparece al final, para que el revelado no mueva el layout.
  const afterReveal = revealing ? "invisible" : undefined;

  return (
    <div className="flex flex-col gap-3">
      <ToolActivity items={activityFromTrace(message.trace)} />
      {message.status === "error" ? (
        <TurnNotice title="No se pudo responder" onRetry={onRetry}>
          {message.content}
        </TurnNotice>
      ) : (
        <div
          className={cn(
            abstained &&
              "flex flex-col gap-2 rounded-lg border border-amber-500/50 bg-amber-500/5 px-4 py-3",
          )}
        >
          {abstained && (
            <p className="flex items-center gap-2 text-sm font-medium">
              <ShieldAlert className="size-4 shrink-0 text-amber-600 dark:text-amber-400" />
              No encontré esto en la documentación disponible
            </p>
          )}
          <ProgressiveText
            content={message.content}
            citations={message.citations}
            revealing={revealing}
            onRevealed={finishReveal}
          />
        </div>
      )}
      <div className={afterReveal}>
        <AgentTrace message={message} />
      </div>
      {onFollowUp && message.follow_up_questions.length > 0 && (
        <ul aria-label="Preguntas para seguir" className={cn("flex flex-wrap gap-2", afterReveal)}>
          {message.follow_up_questions.map((question) => (
            <li key={question}>
              <button
                type="button"
                className="rounded-2xl border bg-card px-3 py-1.5 text-left text-sm outline-none hover:border-accent-ws focus-visible:ring-2 focus-visible:ring-ring"
                onClick={() => onFollowUp(question)}
              >
                {question}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
