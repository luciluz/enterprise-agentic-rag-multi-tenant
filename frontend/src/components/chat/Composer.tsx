import { SendHorizontal, Square } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";

/** Límite de la API para una pregunta. */
const MAX_CHARS = 4000;

export function Composer({
  running,
  disabled,
  onSend,
  onStop,
}: {
  /** Hay un turno en curso: se puede seguir escribiendo, pero no enviar. */
  running: boolean;
  disabled: boolean;
  /** `onSent` avisa que el texto ya se envió; si falla, se conserva en el editor. */
  onSend: (text: string, onSent: () => void) => void;
  onStop: () => void;
}) {
  const [draft, setDraft] = useState("");
  const canSend = !running && !disabled && draft.trim() !== "";
  const send = () => {
    if (canSend) onSend(draft, () => setDraft(""));
  };

  return (
    <form
      className="mx-auto w-full max-w-3xl px-6 pt-2 pb-4"
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      <div className="flex items-end gap-2">
        <Textarea
          autoFocus
          aria-label="Tu consulta"
          placeholder="Escribí tu consulta…"
          rows={2}
          maxLength={MAX_CHARS}
          className="field-sizing-content max-h-40 min-h-14 resize-none"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            // `isComposing`: ese Enter confirma un acento o un ideograma, no envía.
            if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
            e.preventDefault();
            send();
          }}
        />
        {running ? (
          <Button size="icon" variant="outline" aria-label="Detener" onClick={onStop}>
            <Square className="fill-current" />
          </Button>
        ) : (
          <Button type="submit" size="icon" aria-label="Enviar" disabled={!canSend}>
            <SendHorizontal />
          </Button>
        )}
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        Enter envía, Shift + Enter agrega una línea. Verificá las respuestas con sus fuentes.
      </p>
    </form>
  );
}
