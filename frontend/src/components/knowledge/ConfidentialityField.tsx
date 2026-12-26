import { useId } from "react";

import type { Confidentiality } from "@/api/types";
import { Label, Select } from "@/components/ui/field";
import { CONFIDENTIALITY_LABELS } from "@/lib/format";

export function ConfidentialityField({
  value,
  onChange,
}: {
  value: Confidentiality;
  onChange: (value: Confidentiality) => void;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>Confidencialidad</Label>
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value as Confidentiality)}>
        {Object.entries(CONFIDENTIALITY_LABELS).map(([key, label]) => (
          <option key={key} value={key}>
            {label}
          </option>
        ))}
      </Select>
    </div>
  );
}
