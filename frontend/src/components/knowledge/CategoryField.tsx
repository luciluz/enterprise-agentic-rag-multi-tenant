import { useId } from "react";

import { Input, Label } from "@/components/ui/field";

/** Combobox nativo: sugiere las categorías existentes y admite una nueva. */
export function CategoryField({
  value,
  categories,
  onChange,
}: {
  value: string;
  categories: string[];
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>Categoría</Label>
      <Input
        id={id}
        list={`${id}-options`}
        value={value}
        maxLength={64}
        required
        placeholder="Elegí una o escribí una nueva"
        onChange={(e) => onChange(e.target.value)}
      />
      <datalist id={`${id}-options`}>
        {categories.map((category) => (
          <option key={category} value={category} />
        ))}
      </datalist>
    </div>
  );
}
