import type { StepTrace, ToolTrace } from "@/api/types";

export interface ActivityItem {
  id: string;
  label: string;
  state: "running" | "ok" | "failed";
  summary: string | null;
}

export const SUBMIT_TOOL = "submit_final_answer";

/** Llamadas que el agente rechazó sin ejecutar: figuran en la traza, no en la actividad. */
const NOT_EXECUTED = new Set(["duplicate_call", "too_many_calls", "submit_alone"]);

/** Reconstruye la etiqueta de `tool.started`, que la traza persistida no guarda. */
function toolLabel({ tool, args }: ToolTrace): string {
  if (tool === "search_knowledge_base" && typeof args.query === "string") {
    const category = typeof args.category === "string" ? args.category : "toda la base";
    return `Buscando en ${category}: «${args.query}»`;
  }
  if (tool === "get_document_context") {
    return args.mode === "section" ? "Leyendo sección completa…" : "Leyendo sección contigua…";
  }
  if (tool === "list_documents") return "Revisando documentos disponibles…";
  return "Preparando consulta…";
}

/** Actividad de un turno terminado, igual a la que se vio en vivo. */
export function activityFromTrace(trace: StepTrace[]): ActivityItem[] {
  return trace.flatMap((step) =>
    step.tools
      .filter((t) => t.tool !== SUBMIT_TOOL && !NOT_EXECUTED.has(t.error ?? ""))
      .map((t) => ({
        id: `${step.step}:${t.call_id}`,
        label: toolLabel(t),
        state: t.ok ? ("ok" as const) : ("failed" as const),
        summary: t.summary,
      })),
  );
}
