import { MessageSquare, SendHorizontal } from "lucide-react";
import { useState } from "react";

import type { Role, Workspace } from "@/api/types";
import { SuggestedQuestions } from "@/components/chat/SuggestedQuestions";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";

/** Vista previa del chat: muestra las preguntas sugeridas y deja el texto en el editor. */
export function ChatView({ workspace, role }: { workspace: Workspace; role: Role }) {
  // TODO(fase-9): historial, envío por SSE, citas y traza.
  const [draft, setDraft] = useState("");
  const questions = workspace.suggested_questions.filter((q) => q.role === role.key);

  return (
    <section className="flex h-full flex-col">
      <div className="flex-1 overflow-y-auto p-6">
        <div className="mx-auto flex min-h-full max-w-3xl flex-col items-center justify-center gap-6">
          <div className="flex flex-col items-center gap-2 text-center">
            <MessageSquare className="size-8 text-accent-ws" />
            <h2 className="text-xl font-semibold">¿En qué te ayudo?</h2>
            <p className="text-sm text-muted-foreground">
              Consultá los manuales, políticas y procedimientos de{" "}
              {workspace.name.replace(/\.$/, "")}.
            </p>
          </div>
          <SuggestedQuestions questions={questions} onSelect={setDraft} />
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl px-6 pb-4">
        <div className="flex items-end gap-2">
          <Textarea
            aria-label="Tu consulta"
            placeholder="Escribí tu consulta…"
            rows={2}
            className="resize-none"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          <Button size="icon" aria-label="Enviar" disabled>
            <SendHorizontal />
          </Button>
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          El envío de consultas todavía no está habilitado en la interfaz.
        </p>
      </div>
    </section>
  );
}
