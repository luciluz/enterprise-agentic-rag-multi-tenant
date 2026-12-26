import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { useUpdateDocument } from "@/api/queries";
import type { DocumentPatch, KbDocument, Role } from "@/api/types";
import { CategoryField } from "@/components/knowledge/CategoryField";
import { ConfidentialityField } from "@/components/knowledge/ConfidentialityField";
import { RolesField } from "@/components/knowledge/RolesField";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/dialog";
import { withAdminRoles } from "@/lib/roles";

/** Solo lo que cambió respecto del documento. */
function diff(document: KbDocument, next: Required<DocumentPatch>): DocumentPatch {
  const patch: DocumentPatch = {};
  if (next.category !== document.category) patch.category = next.category;
  if (next.confidentiality !== document.confidentiality) {
    patch.confidentiality = next.confidentiality;
  }
  const before = [...(document.allowed_roles ?? [])].sort().join();
  if ([...next.allowed_roles].sort().join() !== before) patch.allowed_roles = next.allowed_roles;
  return patch;
}

function PermissionsForm({
  document,
  roles,
  categories,
  onClose,
}: {
  document: KbDocument;
  roles: Role[];
  categories: string[];
  onClose: () => void;
}) {
  const [category, setCategory] = useState(document.category);
  const [confidentiality, setConfidentiality] = useState(document.confidentiality);
  const [selected, setSelected] = useState(document.allowed_roles ?? []);
  const update = useUpdateDocument();

  const patch = diff(document, {
    category: category.trim(),
    confidentiality,
    allowed_roles: withAdminRoles(roles, selected),
  });
  const unchanged = Object.keys(patch).length === 0;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    update.mutate(
      { id: document.id, patch },
      {
        onSuccess: () => {
          toast.success("Permisos actualizados");
          onClose();
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <CategoryField value={category} categories={categories} onChange={setCategory} />
      <ConfidentialityField value={confidentiality} onChange={setConfidentiality} />
      <RolesField roles={roles} selected={selected} onChange={setSelected} />
      <DialogFooter>
        <Button variant="outline" onClick={onClose}>
          Cancelar
        </Button>
        <Button type="submit" disabled={unchanged || !category.trim() || update.isPending}>
          Guardar
        </Button>
      </DialogFooter>
    </form>
  );
}

export function PermissionsEditor({
  document,
  roles,
  categories,
  onClose,
}: {
  document: KbDocument | null;
  roles: Role[];
  categories: string[];
  onClose: () => void;
}) {
  return (
    <Dialog open={document !== null} onOpenChange={(open) => !open && onClose()}>
      {document && (
        <DialogContent title="Editar permisos" description={document.title}>
          <PermissionsForm
            document={document}
            roles={roles}
            categories={categories}
            onClose={onClose}
          />
        </DialogContent>
      )}
    </Dialog>
  );
}
