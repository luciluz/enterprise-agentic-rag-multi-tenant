import { Check, Clock, Loader2, Minus, X } from "lucide-react";
import { useEffect, useState } from "react";

import type { ActivityItem } from "@/lib/activity";
import type { ChatRun } from "@/stores/chat";

function Countdown({ until }: { until: number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, []);
  const seconds = Math.ceil((until - now) / 1000);
  // Se actualiza cada segundo: un lector de pantalla no debe anunciar cada cambio.
  return (
    <span aria-live="off">{seconds > 0 ? `reintentando en ${seconds} s…` : "reintentando…"}</span>
  );
}

function StateIcon({ state, live }: { state: ActivityItem["state"]; live: boolean }) {
  if (state === "ok") {
    return <Check aria-label="Listo" className="text-emerald-600 dark:text-emerald-400" />;
  }
  if (state === "failed") {
    return <X aria-label="Sin éxito" className="text-amber-600 dark:text-amber-400" />;
  }
  return live ? (
    <Loader2 aria-label="En curso" className="animate-spin" />
  ) : (
    <Minus aria-label="Interrumpido" />
  );
}

/** Línea de tiempo de lo que hizo el agente; con `run` en curso muestra también qué hace ahora. */
export function ToolActivity({ items, run }: { items: ActivityItem[]; run?: ChatRun }) {
  const live = run?.status === "running";
  const idle = live && !items.some((i) => i.state === "running");
  if (items.length === 0 && !live) return null;

  return (
    <ul
      aria-label="Actividad del agente"
      className="flex flex-col gap-1.5 text-sm text-muted-foreground [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0"
    >
      {items.map((item) => (
        <li key={item.id} className="flex gap-2">
          <StateIcon state={item.state} live={live} />
          <span className="min-w-0 break-words">
            {item.label}
            {item.summary && <span className="opacity-80"> · {item.summary}</span>}
          </span>
        </li>
      ))}
      {run?.retry ? (
        <li className="flex gap-2 text-amber-700 dark:text-amber-400">
          <Clock />
          <span>
            {run.retry.reason}, <Countdown key={run.retry.until} until={run.retry.until} />
          </span>
        </li>
      ) : (
        idle && (
          <li className="flex gap-2">
            <Loader2 className="animate-spin" />
            {run.phase}
          </li>
        )
      )}
    </ul>
  );
}
