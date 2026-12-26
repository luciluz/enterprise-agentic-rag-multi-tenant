import { CheckCircle2, CircleAlert, Clock, Loader2, RefreshCw, Shield, Trash2 } from "lucide-react";

import type { DocumentStatus, KbDocument, Role } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/cn";
import { CONFIDENTIALITY_LABELS, formatDate, plural, STATUS_LABELS } from "@/lib/format";
import { FALLBACK_COLOR } from "@/lib/roles";

const STATUS_STYLE: Record<DocumentStatus, { icon: typeof Clock; className: string }> = {
  pending: { icon: Clock, className: "text-muted-foreground" },
  processing: { icon: Loader2, className: "text-sky-600 dark:text-sky-400" },
  ready: { icon: CheckCircle2, className: "text-emerald-600 dark:text-emerald-400" },
  failed: { icon: CircleAlert, className: "text-destructive" },
};

function StatusBadge({ document }: { document: KbDocument }) {
  const { icon: Icon, className } = STATUS_STYLE[document.status];
  const badge = (
    <Badge className={className} tabIndex={document.error ? 0 : undefined}>
      <Icon className={cn(document.status === "processing" && "animate-spin")} />
      {STATUS_LABELS[document.status]}
    </Badge>
  );
  return document.error ? <Tooltip content={document.error}>{badge}</Tooltip> : badge;
}

export interface DocumentActions {
  onEdit: (document: KbDocument) => void;
  onReindex: (document: KbDocument) => void;
  onDelete: (document: KbDocument) => void;
}

export function DocumentRow({
  document,
  roles,
  actions,
}: {
  document: KbDocument;
  roles: Role[];
  /** Ausente para los roles que no administran la base de conocimiento. */
  actions?: DocumentActions;
}) {
  return (
    <tr className="border-t align-top">
      <td className="px-3 py-3">
        <p className="font-medium">{document.title}</p>
        <p className="text-xs break-all text-muted-foreground">
          {document.source_filename} · {formatDate(document.updated_at)}
          {document.status === "ready" &&
            ` · ${plural(document.chunk_count, "fragmento", "fragmentos")}`}
        </p>
      </td>
      <td className="px-3 py-3">{document.category}</td>
      <td className="px-3 py-3">
        <Badge
          className={cn(
            document.confidentiality === "confidential" &&
              "border-amber-500 text-amber-700 dark:text-amber-400",
          )}
        >
          {CONFIDENTIALITY_LABELS[document.confidentiality]}
        </Badge>
      </td>
      <td className="px-3 py-3">
        <StatusBadge document={document} />
      </td>
      {actions && (
        <>
          <td className="px-3 py-3">
            <div className="flex flex-wrap gap-1">
              {(document.allowed_roles ?? []).map((key) => {
                const role = roles.find((r) => r.key === key);
                return (
                  <Badge key={key} style={{ borderColor: role?.color ?? FALLBACK_COLOR }}>
                    {role?.label ?? key}
                  </Badge>
                );
              })}
            </div>
          </td>
          <td className="px-3 py-2">
            <div className="flex justify-end gap-1">
              <Tooltip content="Editar permisos">
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Editar permisos de ${document.title}`}
                  onClick={() => actions.onEdit(document)}
                >
                  <Shield />
                </Button>
              </Tooltip>
              <Tooltip content="Volver a indexar">
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Volver a indexar ${document.title}`}
                  disabled={document.status === "pending" || document.status === "processing"}
                  onClick={() => actions.onReindex(document)}
                >
                  <RefreshCw />
                </Button>
              </Tooltip>
              <Tooltip content="Borrar">
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Borrar ${document.title}`}
                  onClick={() => actions.onDelete(document)}
                >
                  <Trash2 />
                </Button>
              </Tooltip>
            </div>
          </td>
        </>
      )}
    </tr>
  );
}
