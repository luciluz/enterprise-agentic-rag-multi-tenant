import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { useCreateWorkspace } from "@/api/queries";
import type { WorkspaceTemplate } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/dialog";
import { Input, Label, Textarea } from "@/components/ui/field";
import { defaultRole } from "@/lib/roles";
import { useUiStore } from "@/stores/ui";

// Espejo de ROLE_TEMPLATES (`services/workspaces.py`), solo para describir cada opción.
const TEMPLATES: { value: WorkspaceTemplate; label: string; roles: string }[] = [
  { value: "generica", label: "Genérica", roles: "Operador · Supervisor · Dirección" },
  {
    value: "comercial",
    label: "Comercial",
    roles: "Vendedor / Operador · Supervisor comercial · Dirección y RRHH",
  },
  {
    value: "salud",
    label: "Salud",
    roles: "Recepción / Administración · Médicos y Enfermería · Dirección médica y RRHH",
  },
];

function CreateWorkspaceForm({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [template, setTemplate] = useState<WorkspaceTemplate>("generica");
  const create = useCreateWorkspace();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate(
      { name: name.trim(), description: description.trim(), template },
      {
        onSuccess: (workspace) => {
          const role = defaultRole(workspace);
          if (role) useUiStore.getState().setWorkspace(workspace.id, role.key);
          toast.success(`Workspace «${workspace.name}» creado`);
          onClose();
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ws-name">Nombre</Label>
        <Input
          id="ws-name"
          value={name}
          maxLength={80}
          required
          autoFocus
          onChange={(e) => setName(e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ws-description">Descripción (opcional)</Label>
        <Textarea
          id="ws-description"
          value={description}
          maxLength={500}
          rows={2}
          onChange={(e) => setDescription(e.target.value)}
        />
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">Plantilla de roles</legend>
        {TEMPLATES.map((option) => (
          <label
            key={option.value}
            className="flex cursor-pointer gap-3 rounded-md border p-3 has-checked:border-ring has-checked:bg-muted"
          >
            <input
              type="radio"
              name="template"
              value={option.value}
              checked={template === option.value}
              onChange={() => setTemplate(option.value)}
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">{option.label}</span>
              <span className="text-xs text-muted-foreground">{option.roles}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <DialogFooter>
        <Button variant="outline" onClick={onClose}>
          Cancelar
        </Button>
        <Button type="submit" disabled={!name.trim() || create.isPending}>
          {create.isPending ? "Creando…" : "Crear"}
        </Button>
      </DialogFooter>
    </form>
  );
}

export function CreateWorkspaceDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Crear workspace"
        description="Una empresa aislada, con sus propios roles y documentos."
      >
        <CreateWorkspaceForm onClose={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}
