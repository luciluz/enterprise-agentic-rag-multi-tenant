import type { SuggestedQuestion } from "@/api/types";

export function SuggestedQuestions({
  questions,
  disabled,
  onSelect,
}: {
  questions: SuggestedQuestion[];
  disabled: boolean;
  /** Elegir una pregunta la envía directamente. */
  onSelect: (text: string) => void;
}) {
  if (questions.length === 0) return null;
  return (
    <ul className="grid w-full gap-2 sm:grid-cols-2" aria-label="Preguntas sugeridas">
      {questions.map((question) => (
        <li key={question.text} className="flex">
          <button
            type="button"
            disabled={disabled}
            onClick={() => onSelect(question.text)}
            className="flex w-full flex-col gap-1 rounded-lg border bg-card p-3 text-left text-sm outline-none hover:border-accent-ws disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span className="text-xs font-medium text-muted-foreground uppercase">
              {question.tag}
            </span>
            {question.text}
          </button>
        </li>
      ))}
    </ul>
  );
}
