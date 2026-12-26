import { FileUp } from "lucide-react";
import { useState, type DragEvent, type FormEvent } from "react";
import { toast } from "sonner";

import { useUploadDocument } from "@/api/queries";
import type { Confidentiality, Role } from "@/api/types";
import { CategoryField } from "@/components/knowledge/CategoryField";
import { ConfidentialityField } from "@/components/knowledge/ConfidentialityField";
import { RolesField } from "@/components/knowledge/RolesField";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/dialog";
import { Input, Label } from "@/components/ui/field";
import { cn } from "@/lib/cn";
import { withAdminRoles } from "@/lib/roles";

const EXTENSIONS = [".pdf", ".docx", ".md", ".txt"];
// Coincide con MAX_UPLOAD_MB por defecto; el servidor es quien lo hace cumplir.
const MAX_MB = 20;

function validate(file: File): string | null {
  if (!EXTENSIONS.some((ext) => file.name.toLowerCase().endsWith(ext))) {
    return "Formato no soportado. Subí un PDF, DOCX, MD o TXT.";
  }
  if (file.size > MAX_MB * 1024 * 1024) return `El archivo supera los ${MAX_MB} MB.`;
  return null;
}

function UploadForm({
  roles,
  categories,
  onClose,
}: {
  roles: Role[];
  categories: string[];
  onClose: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("");
  const [confidentiality, setConfidentiality] = useState<Confidentiality>("internal");
  const [selected, setSelected] = useState<string[]>([]);
  const upload = useUploadDocument();

  const pick = (next: File | undefined) => {
    if (!next) return;
    const error = validate(next);
    setFileError(error);
    setFile(error ? null : next);
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    pick(event.dataTransfer.files[0]);
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!file) return;
    upload.mutate(
      {
        file,
        title: title.trim() || undefined,
        category: category.trim(),
        confidentiality,
        allowed_roles: withAdminRoles(roles, selected),
      },
      {
        onSuccess: (document) => {
          toast.success(`«${document.title}» quedó en cola para indexar`);
          onClose();
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
        className={cn(
          "flex cursor-pointer flex-col items-center gap-2 rounded-md border-2 border-dashed p-6 text-center text-sm focus-within:border-ring",
          dragging && "border-ring bg-muted",
        )}
      >
        <FileUp className="size-6 text-muted-foreground" />
        <span className="font-medium break-all">
          {file ? file.name : "Arrastrá un archivo o hacé click para elegirlo"}
        </span>
        <span className="text-xs text-muted-foreground">
          PDF, DOCX, MD o TXT · hasta {MAX_MB} MB
        </span>
        <input
          type="file"
          className="sr-only"
          accept={EXTENSIONS.join(",")}
          onChange={(e) => pick(e.target.files?.[0])}
        />
      </label>
      {fileError && (
        <p role="alert" className="text-sm text-destructive">
          {fileError}
        </p>
      )}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="doc-title">Título (opcional)</Label>
        <Input
          id="doc-title"
          value={title}
          maxLength={200}
          placeholder="Por defecto, el nombre del archivo"
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>
      <CategoryField value={category} categories={categories} onChange={setCategory} />
      <ConfidentialityField value={confidentiality} onChange={setConfidentiality} />
      <RolesField roles={roles} selected={selected} onChange={setSelected} />
      <DialogFooter>
        <Button variant="outline" onClick={onClose}>
          Cancelar
        </Button>
        <Button type="submit" disabled={!file || !category.trim() || upload.isPending}>
          {upload.isPending ? "Subiendo…" : "Subir documento"}
        </Button>
      </DialogFooter>
    </form>
  );
}

export function UploadDialog({
  open,
  onOpenChange,
  roles,
  categories,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  roles: Role[];
  categories: string[];
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Subir documento"
        description="No subas documentos reales ni confidenciales: el Free Tier de Gemini puede usar los datos."
      >
        <UploadForm roles={roles} categories={categories} onClose={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}
