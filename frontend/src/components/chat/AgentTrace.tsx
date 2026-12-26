import { Check, ChevronRight, X } from "lucide-react";

import type { Message, TokenUsage, ToolTrace } from "@/api/types";
import { SUBMIT_TOOL } from "@/lib/activity";
import { formatMs, formatNumber, plural } from "@/lib/format";

const totalTokens = (usage: TokenUsage) => usage.prompt + usage.output + usage.thoughts;

function describeArgs({ tool, args }: ToolTrace): string {
  // Los argumentos del cierre son la respuesta entera, que ya está a la vista.
  if (tool === SUBMIT_TOOL) {
    const count = Array.isArray(args.citations) ? args.citations.length : 0;
    return args.abstained === true ? "abstención" : plural(count, "cita", "citas");
  }
  return Object.entries(args)
    .filter(([, value]) => value !== null)
    .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(" · ");
}

function ToolCells({ tool }: { tool: ToolTrace | undefined }) {
  if (!tool) {
    return (
      <td colSpan={4} className="px-2 py-1.5 text-muted-foreground">
        Sin llamadas a herramientas
      </td>
    );
  }
  return (
    <>
      <td className="px-2 py-1.5 font-mono">{tool.tool}</td>
      <td className="min-w-40 px-2 py-1.5 break-words">{describeArgs(tool)}</td>
      <td className="min-w-28 px-2 py-1.5">
        <span className="flex gap-1">
          {tool.ok ? (
            <Check
              aria-label="Correcta"
              className="size-3.5 shrink-0 text-emerald-600 dark:text-emerald-400"
            />
          ) : (
            <X aria-label="Fallida" className="size-3.5 shrink-0 text-destructive" />
          )}
          {tool.summary}
        </span>
      </td>
      <td className="px-2 py-1.5 whitespace-nowrap">{formatMs(tool.latency_ms)}</td>
    </>
  );
}

/** Traza del turno: qué hizo el agente en cada paso, cuánto tardó y cuántos tokens usó. */
export function AgentTrace({ message }: { message: Message }) {
  const { trace, usage, latency_ms: latency, model } = message;
  if (trace.length === 0) return null;
  const retries = trace.reduce((sum, s) => sum + s.retries, 0);
  const waited = trace.reduce((sum, s) => sum + s.rate_limit_wait_s, 0);

  return (
    <details className="group text-xs">
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 rounded text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-3.5 transition-transform group-open:rotate-90" />
        Ver traza del agente ({plural(trace.length, "paso", "pasos")}
        {latency !== null && `, ${formatMs(latency)}`})
      </summary>
      <div className="mt-2 overflow-x-auto rounded-md border">
        <table className="w-full text-left">
          <thead className="bg-muted text-muted-foreground">
            <tr>
              {["Paso", "Herramienta", "Argumentos", "Resultado", "Latencia", "LLM", "Tokens"].map(
                (title) => (
                  <th key={title} className="px-2 py-1.5 font-medium">
                    {title}
                  </th>
                ),
              )}
            </tr>
          </thead>
          <tbody className="align-top">
            {trace.map((step) =>
              (step.tools.length > 0 ? step.tools : [undefined]).map((tool, i) => (
                <tr key={`${step.step}:${i}`} className="border-t">
                  {i === 0 && (
                    <td rowSpan={step.tools.length || 1} className="px-2 py-1.5">
                      {step.step}
                    </td>
                  )}
                  <ToolCells tool={tool} />
                  {i === 0 && (
                    <>
                      <td
                        rowSpan={step.tools.length || 1}
                        className="px-2 py-1.5 whitespace-nowrap"
                      >
                        {formatMs(step.llm_latency_ms)}
                      </td>
                      <td rowSpan={step.tools.length || 1} className="px-2 py-1.5">
                        {formatNumber(totalTokens(step.usage))}
                      </td>
                    </>
                  )}
                </tr>
              )),
            )}
          </tbody>
        </table>
        <dl className="flex flex-wrap gap-x-4 gap-y-1 border-t bg-muted/50 px-2 py-1.5 [&_dd]:font-medium [&_dt]:text-muted-foreground [&>div]:flex [&>div]:gap-1">
          {model && (
            <div>
              <dt>Modelo:</dt>
              <dd>{model}</dd>
            </div>
          )}
          {usage && (
            <div>
              <dt>Tokens:</dt>
              <dd>
                {formatNumber(totalTokens(usage))} ({formatNumber(usage.prompt)} de entrada,{" "}
                {formatNumber(usage.output)} de salida, {formatNumber(usage.thoughts)} de
                razonamiento)
              </dd>
            </div>
          )}
          <div>
            <dt>Reintentos:</dt>
            <dd>{retries}</dd>
          </div>
          {waited >= 0.1 && (
            <div>
              <dt>Espera por cupo:</dt>
              <dd>{formatMs(waited * 1000)}</dd>
            </div>
          )}
        </dl>
      </div>
    </details>
  );
}
