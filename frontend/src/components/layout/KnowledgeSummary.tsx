import { CheckCircle2, CircleAlert, Loader2 } from "lucide-react";

import { isIndexing, useDocuments } from "@/api/queries";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/state";
import { plural } from "@/lib/format";

/** Resumen del estado de los documentos en la barra lateral. */
export function KnowledgeSummary() {
  const documents = useDocuments();
  if (documents.isPending) return <Skeleton className="h-16" />;
  if (documents.isError) {
    return <ErrorState error={documents.error} onRetry={() => void documents.refetch()} />;
  }

  const ready = documents.data.filter((d) => d.status === "ready").length;
  const indexing = documents.data.filter(isIndexing).length;
  const failed = documents.data.filter((d) => d.status === "failed").length;

  return (
    <ul className="flex flex-col gap-2 px-2 text-sm">
      <li className="flex items-center gap-2">
        <CheckCircle2 className="size-4 text-emerald-600 dark:text-emerald-400" />
        {plural(ready, "listo", "listos")}
      </li>
      {indexing > 0 && (
        <li className="flex items-center gap-2">
          <Loader2 className="size-4 animate-spin text-sky-600 dark:text-sky-400" />
          {indexing} indexando
        </li>
      )}
      {failed > 0 && (
        <li className="flex items-center gap-2">
          <CircleAlert className="size-4 text-destructive" />
          {failed} con error
        </li>
      )}
    </ul>
  );
}
