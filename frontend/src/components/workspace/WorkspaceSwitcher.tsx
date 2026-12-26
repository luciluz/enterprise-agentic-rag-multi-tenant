import { ChevronDown, Plus } from "lucide-react";
import { useState } from "react";

import type { Workspace } from "@/api/types";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { CreateWorkspaceDialog } from "@/components/workspace/CreateWorkspaceDialog";
import { defaultRole } from "@/lib/roles";
import { useUiStore } from "@/stores/ui";

function Dot({ color }: { color: string }) {
  return (
    <span aria-hidden className="size-2.5 shrink-0 rounded-full" style={{ background: color }} />
  );
}

export function WorkspaceSwitcher({
  workspaces,
  current,
}: {
  workspaces: Workspace[];
  current: Workspace;
}) {
  const [creating, setCreating] = useState(false);
  const setWorkspace = useUiStore((s) => s.setWorkspace);

  const select = (id: string) => {
    const next = workspaces.find((w) => w.id === id);
    const role = next && defaultRole(next);
    if (next && role && next.id !== current.id) setWorkspace(next.id, role.key);
  };

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" className="max-w-72" aria-label="Cambiar de workspace">
            <Dot color={current.accent_color} />
            <span className="truncate">{current.name}</span>
            <ChevronDown />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          <DropdownMenuRadioGroup value={current.id} onValueChange={select}>
            {workspaces.map((workspace) => (
              <DropdownMenuRadioItem key={workspace.id} value={workspace.id}>
                <Dot color={workspace.accent_color} />
                {workspace.name}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setCreating(true)}>
            <Plus />
            Crear workspace
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <CreateWorkspaceDialog open={creating} onOpenChange={setCreating} />
    </>
  );
}
