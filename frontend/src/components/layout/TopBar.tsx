import { Moon, Sun } from "lucide-react";

import type { Workspace } from "@/api/types";
import { Button } from "@/components/ui/button";
import { RoleSwitcher } from "@/components/workspace/RoleSwitcher";
import { WorkspaceSwitcher } from "@/components/workspace/WorkspaceSwitcher";
import { useUiStore } from "@/stores/ui";

export function TopBar({
  workspaces,
  workspace,
}: {
  workspaces: Workspace[];
  workspace: Workspace;
}) {
  const theme = useUiStore((s) => s.theme);
  const toggleTheme = useUiStore((s) => s.toggleTheme);
  return (
    <header className="grid h-14 shrink-0 grid-cols-[1fr_auto_1fr] items-center gap-4 border-b border-t-2 border-t-accent-ws bg-card px-4">
      <div className="min-w-0 justify-self-start">
        <WorkspaceSwitcher workspaces={workspaces} current={workspace} />
      </div>
      <h1 className="text-sm font-semibold">Copiloto Interno</h1>
      <div className="flex items-center gap-2 justify-self-end">
        <RoleSwitcher workspace={workspace} />
        <Button
          variant="ghost"
          size="icon"
          aria-label={theme === "dark" ? "Usar modo claro" : "Usar modo oscuro"}
          onClick={toggleTheme}
        >
          {theme === "dark" ? <Sun /> : <Moon />}
        </Button>
      </div>
    </header>
  );
}
