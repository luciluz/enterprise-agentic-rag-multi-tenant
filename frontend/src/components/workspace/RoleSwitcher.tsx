import { useQueryClient } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { toast } from "sonner";

import { documentsQuery } from "@/api/queries";
import type { Role, Workspace } from "@/api/types";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { plural } from "@/lib/format";
import { FALLBACK_COLOR } from "@/lib/roles";
import { isCurrentContext, useUiStore } from "@/stores/ui";

export function RoleSwitcher({ workspace }: { workspace: Workspace }) {
  const client = useQueryClient();
  const roleKey = useUiStore((s) => s.role);
  const setRole = useUiStore((s) => s.setRole);
  const current = workspace.roles.find((r) => r.key === roleKey);
  const color = current?.color ?? FALLBACK_COLOR;

  const announce = async (role: Role) => {
    const title = (
      <span>
        Ahora ves como <strong>{role.label}</strong>
      </span>
    );
    try {
      const documents = await client.fetchQuery(documentsQuery(workspace.id, role.key));
      // Si ya se cambió otra vez de rol, este aviso quedó viejo.
      if (!isCurrentContext(workspace.id, role.key)) return;
      const ready = documents.filter((d) => d.status === "ready").length;
      toast(title, {
        description: `${plural(ready, "documento disponible", "documentos disponibles")}.`,
      });
    } catch {
      toast(title);
    }
  };

  const select = (key: string) => {
    const next = workspace.roles.find((r) => r.key === key);
    if (!next || next.key === roleKey) return;
    setRole(next.key);
    void client.invalidateQueries();
    void announce(next);
  };

  return (
    <div className="flex items-center gap-2">
      <span className="text-sm text-muted-foreground">Rol:</span>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="outline"
            aria-label="Cambiar de rol"
            data-testid="role-badge"
            style={{ borderColor: color, background: `${color}1f` }}
          >
            <span aria-hidden className="size-2.5 rounded-full" style={{ background: color }} />
            {current?.label ?? "Elegir rol"}
            <ChevronDown />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuRadioGroup value={roleKey ?? ""} onValueChange={select}>
            {[...workspace.roles]
              .sort((a, b) => a.rank - b.rank)
              .map((role) => (
                <DropdownMenuRadioItem key={role.key} value={role.key}>
                  <span
                    aria-hidden
                    className="size-2.5 rounded-full"
                    style={{ background: role.color }}
                  />
                  {role.label}
                </DropdownMenuRadioItem>
              ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
