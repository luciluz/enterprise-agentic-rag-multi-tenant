import type { Role } from "@/api/types";
import { Checkbox } from "@/components/ui/checkbox";

/** Roles con acceso a un documento. Los que administran la KB van siempre incluidos (§2.3). */
export function RolesField({
  roles,
  selected,
  onChange,
}: {
  roles: Role[];
  selected: string[];
  onChange: (selected: string[]) => void;
}) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-sm font-medium">Roles con acceso</legend>
      {roles.map((role) => (
        <label key={role.key} className="flex items-center gap-2 text-sm">
          <Checkbox
            checked={role.can_manage_kb || selected.includes(role.key)}
            disabled={role.can_manage_kb}
            onCheckedChange={(checked) =>
              onChange(
                checked === true
                  ? [...selected, role.key]
                  : selected.filter((key) => key !== role.key),
              )
            }
          />
          {role.label}
          {role.can_manage_kb && (
            <span className="text-xs text-muted-foreground">
              (administra, siempre tiene acceso)
            </span>
          )}
        </label>
      ))}
    </fieldset>
  );
}
