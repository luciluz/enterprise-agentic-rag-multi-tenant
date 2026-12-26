import { useEffect, useState } from "react";
import { Toaster } from "sonner";

import { useWorkspaces } from "@/api/queries";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/state";
import { TooltipProvider } from "@/components/ui/tooltip";
import { CreateWorkspaceDialog } from "@/components/workspace/CreateWorkspaceDialog";
import { defaultRole } from "@/lib/roles";
import { useUiStore } from "@/stores/ui";

function LoadingShell() {
  return (
    <div className="flex h-screen flex-col gap-3 p-3" aria-label="Cargando">
      <Skeleton className="h-12" />
      <div className="flex flex-1 gap-3">
        <Skeleton className="w-72" />
        <Skeleton className="flex-1" />
      </div>
    </div>
  );
}

function NoWorkspaces() {
  const [creating, setCreating] = useState(false);
  return (
    <div className="flex h-screen items-center justify-center">
      <EmptyState title="Todavía no hay workspaces">
        <p>Creá uno, o cargá los de demostración con «make seed».</p>
        <Button className="mt-3" onClick={() => setCreating(true)}>
          Crear workspace
        </Button>
      </EmptyState>
      <CreateWorkspaceDialog open={creating} onOpenChange={setCreating} />
    </div>
  );
}

function Workspaces() {
  const workspaces = useWorkspaces();
  const workspaceId = useUiStore((s) => s.workspaceId);
  const roleKey = useUiStore((s) => s.role);
  const setWorkspace = useUiStore((s) => s.setWorkspace);
  const setRole = useUiStore((s) => s.setRole);

  const list = workspaces.data;
  const workspace = list?.find((w) => w.id === workspaceId);
  const role = workspace?.roles.find((r) => r.key === roleKey);

  // La selección guardada puede no existir más (por ejemplo, después de `make seed`).
  useEffect(() => {
    if (!list || role) return;
    const target = workspace ?? list[0];
    const fallback = target && defaultRole(target);
    if (!target || !fallback) return;
    if (workspace) setRole(fallback.key);
    else setWorkspace(target.id, fallback.key);
  }, [list, workspace, role, setRole, setWorkspace]);

  useEffect(() => {
    if (workspace) {
      document.documentElement.style.setProperty("--workspace-accent", workspace.accent_color);
    }
  }, [workspace]);

  if (list && workspace && role) {
    return <AppShell workspaces={list} workspace={workspace} role={role} />;
  }
  if (workspaces.isError) {
    return (
      <div className="flex h-screen items-center justify-center">
        <ErrorState error={workspaces.error} onRetry={() => void workspaces.refetch()} />
      </div>
    );
  }
  if (list && list.length === 0) return <NoWorkspaces />;
  return <LoadingShell />;
}

export function App() {
  const theme = useUiStore((s) => s.theme);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  return (
    <TooltipProvider delayDuration={200}>
      <Workspaces />
      <Toaster theme={theme} position="bottom-right" />
    </TooltipProvider>
  );
}
