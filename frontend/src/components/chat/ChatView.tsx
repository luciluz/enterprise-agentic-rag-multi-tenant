import { MessageSquare } from "lucide-react";

import { useMessages, useSendMessage } from "@/api/chat";
import type { Role, Workspace } from "@/api/types";
import { Composer } from "@/components/chat/Composer";
import { MessageList } from "@/components/chat/MessageList";
import { SuggestedQuestions } from "@/components/chat/SuggestedQuestions";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/state";
import { buildTurns, stopRun, useChatStore } from "@/stores/chat";
import { useUiStore } from "@/stores/ui";

function Welcome({
  workspace,
  role,
  disabled,
  onSend,
}: {
  workspace: Workspace;
  role: Role;
  disabled: boolean;
  onSend: (text: string) => void;
}) {
  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto flex min-h-full max-w-3xl flex-col items-center justify-center gap-6">
        <div className="flex flex-col items-center gap-2 text-center">
          <MessageSquare className="size-8 text-accent-ws" />
          <h2 className="text-xl font-semibold">¿En qué te ayudo?</h2>
          <p className="text-sm text-muted-foreground">
            Consultá los manuales, políticas y procedimientos de {workspace.name.replace(/\.$/, "")}
            .
          </p>
        </div>
        <SuggestedQuestions
          questions={workspace.suggested_questions.filter((q) => q.role === role.key)}
          disabled={disabled}
          onSelect={onSend}
        />
      </div>
    </div>
  );
}

function LoadingMessages() {
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4 p-6" aria-label="Cargando conversación">
      <Skeleton className="h-10 w-2/3 self-end" />
      <Skeleton className="h-4 w-1/3" />
      <Skeleton className="h-24" />
    </div>
  );
}

/** Chat de la conversación activa, o la bienvenida si todavía no tiene mensajes. */
export function ChatView({ workspace, role }: { workspace: Workspace; role: Role }) {
  const conversationId = useUiStore((s) => s.activeConversationId);
  const messages = useMessages(conversationId);
  const run = useChatStore((s) => (conversationId ? s.runs[conversationId] : undefined)) ?? null;
  const send = useSendMessage(conversationId);

  const turns = buildTurns(messages.data ?? [], run);
  const loading = conversationId !== null && messages.isPending;
  const failed = messages.isError && messages.data === undefined;
  const sendText = (text: string) => send.mutate(text);

  return (
    <section className="flex h-full flex-col">
      <div className="min-h-0 flex-1">
        {failed ? (
          <ErrorState error={messages.error} onRetry={() => void messages.refetch()} />
        ) : loading ? (
          <LoadingMessages />
        ) : turns.length > 0 ? (
          <MessageList turns={turns} onSend={sendText} />
        ) : (
          <Welcome workspace={workspace} role={role} disabled={send.isPending} onSend={sendText} />
        )}
      </div>
      <Composer
        running={run?.status === "running"}
        disabled={loading || failed || send.isPending}
        onSend={(text, onSent) => send.mutate(text, { onSuccess: onSent })}
        onStop={() => conversationId && stopRun(conversationId)}
      />
    </section>
  );
}
