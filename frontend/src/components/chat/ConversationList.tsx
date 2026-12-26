import { MessageSquare, Plus, Trash2 } from "lucide-react";
import { useState } from "react";

import { useConversations, useCreateConversation, useDeleteConversation } from "@/api/queries";
import type { Conversation } from "@/api/types";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/state";
import { cn } from "@/lib/cn";
import { formatDate } from "@/lib/format";
import { useUiStore } from "@/stores/ui";

export function ConversationList({ onOpen }: { onOpen: () => void }) {
  const conversations = useConversations();
  const create = useCreateConversation();
  const remove = useDeleteConversation();
  const activeId = useUiStore((s) => s.activeConversationId);
  const setActive = useUiStore((s) => s.setActiveConversation);
  const [deleting, setDeleting] = useState<Conversation | null>(null);

  return (
    <div className="flex flex-col gap-2">
      <Button
        variant="outline"
        disabled={create.isPending}
        onClick={() => {
          onOpen();
          create.mutate();
        }}
      >
        <Plus />
        Nuevo chat
      </Button>

      {conversations.isPending ? (
        [0, 1, 2].map((i) => <Skeleton key={i} className="h-11" />)
      ) : conversations.isError ? (
        <ErrorState error={conversations.error} onRetry={() => void conversations.refetch()} />
      ) : conversations.data.length === 0 ? (
        <EmptyState icon={<MessageSquare />} title="Sin conversaciones">
          Cada rol tiene su propio historial.
        </EmptyState>
      ) : (
        <ul className="flex flex-col gap-0.5" aria-label="Conversaciones">
          {conversations.data.map((conversation) => (
            <li
              key={conversation.id}
              className={cn(
                "group flex items-center gap-1 rounded-md pr-1 hover:bg-muted",
                conversation.id === activeId && "bg-muted",
              )}
            >
              <button
                type="button"
                aria-current={conversation.id === activeId}
                className="min-w-0 flex-1 rounded-md px-2 py-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
                onClick={() => {
                  setActive(conversation.id);
                  onOpen();
                }}
              >
                <span className="block truncate text-sm">{conversation.title}</span>
                <span className="block text-xs text-muted-foreground">
                  {formatDate(conversation.updated_at)}
                </span>
              </button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Borrar la conversación ${conversation.title}`}
                className="opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                onClick={() => setDeleting(conversation)}
              >
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
      )}

      <ConfirmDialog
        open={deleting !== null}
        title="Borrar conversación"
        description={`Se borra «${deleting?.title}» con todos sus mensajes.`}
        confirmLabel="Borrar"
        pending={remove.isPending}
        onClose={() => setDeleting(null)}
        onConfirm={() =>
          deleting && remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })
        }
      />
    </div>
  );
}
