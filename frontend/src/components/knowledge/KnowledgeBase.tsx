import { FileText, Upload } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { useDeleteDocument, useDocuments, useReindexDocument } from "@/api/queries";
import type { KbDocument, Role, Workspace } from "@/api/types";
import { DocumentRow, type DocumentActions } from "@/components/knowledge/DocumentRow";
import { PermissionsEditor } from "@/components/knowledge/PermissionsEditor";
import { UploadDialog } from "@/components/knowledge/UploadDialog";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/state";
import { plural } from "@/lib/format";

export function KnowledgeBase({ workspace, role }: { workspace: Workspace; role: Role }) {
  const documents = useDocuments();
  const reindex = useReindexDocument();
  const remove = useDeleteDocument();
  const [uploading, setUploading] = useState(false);
  const [editing, setEditing] = useState<KbDocument | null>(null);
  const [deleting, setDeleting] = useState<KbDocument | null>(null);

  const canManage = role.can_manage_kb;
  const list = documents.data ?? [];
  const categories = [...new Set(list.map((d) => d.category))].sort();
  const admin = workspace.roles.find((r) => r.can_manage_kb);

  const actions: DocumentActions | undefined = canManage
    ? {
        onEdit: setEditing,
        onDelete: setDeleting,
        onReindex: (document) =>
          reindex.mutate(document.id, {
            onSuccess: () => toast.success(`«${document.title}» volvió a la cola`),
          }),
      }
    : undefined;

  const uploadButton = (
    <Button onClick={() => setUploading(true)}>
      <Upload />
      Subir documento
    </Button>
  );

  return (
    <section className="flex h-full flex-col gap-4 overflow-y-auto p-6">
      <header className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold">Base de conocimiento</h2>
          <p className="text-sm text-muted-foreground">
            {documents.data
              ? `${plural(list.length, "documento visible", "documentos visibles")} para tu rol`
              : "Documentos visibles para tu rol"}
            {!canManage && " · solo lectura"}
          </p>
        </div>
        {canManage && uploadButton}
      </header>

      {documents.isPending ? (
        <div className="flex flex-col gap-2" aria-label="Cargando documentos">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-14" />
          ))}
        </div>
      ) : documents.isError ? (
        <ErrorState error={documents.error} onRetry={() => void documents.refetch()} />
      ) : list.length === 0 ? (
        <EmptyState
          icon={<FileText />}
          title="Todavía no hay documentos"
          className="rounded-lg border border-dashed py-12"
        >
          {canManage
            ? "Subí el primer documento para empezar a consultar."
            : `Para subir documentos, cambiá al rol «${admin?.label ?? "administrador"}».`}
        </EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full text-left text-sm">
            <thead className="bg-muted text-xs text-muted-foreground uppercase">
              <tr>
                <th className="px-3 py-2 font-medium">Documento</th>
                <th className="px-3 py-2 font-medium">Categoría</th>
                <th className="px-3 py-2 font-medium">Confidencialidad</th>
                <th className="px-3 py-2 font-medium">Estado</th>
                {canManage && (
                  <>
                    <th className="px-3 py-2 font-medium">Acceso</th>
                    <th className="px-3 py-2">
                      <span className="sr-only">Acciones</span>
                    </th>
                  </>
                )}
              </tr>
            </thead>
            <tbody>
              {list.map((document) => (
                <DocumentRow
                  key={document.id}
                  document={document}
                  roles={workspace.roles}
                  actions={actions}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}

      <UploadDialog
        open={uploading}
        onOpenChange={setUploading}
        roles={workspace.roles}
        categories={categories}
      />
      <PermissionsEditor
        document={editing}
        roles={workspace.roles}
        categories={categories}
        onClose={() => setEditing(null)}
      />
      <ConfirmDialog
        open={deleting !== null}
        title="Borrar documento"
        description={`Se borran «${deleting?.title}», sus fragmentos y el archivo. No se puede deshacer.`}
        confirmLabel="Borrar"
        pending={remove.isPending}
        onClose={() => setDeleting(null)}
        onConfirm={() =>
          deleting &&
          remove.mutate(deleting.id, {
            onSuccess: () => {
              toast.success("Documento borrado");
              setDeleting(null);
            },
          })
        }
      />
    </section>
  );
}
