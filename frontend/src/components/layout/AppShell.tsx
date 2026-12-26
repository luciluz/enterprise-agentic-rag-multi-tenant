import { useState } from "react";

import type { Role, Workspace } from "@/api/types";
import { ChatView } from "@/components/chat/ChatView";
import { KnowledgeBase } from "@/components/knowledge/KnowledgeBase";
import { Sidebar, type View } from "@/components/layout/Sidebar";
import { TopBar } from "@/components/layout/TopBar";
import { useUiStore } from "@/stores/ui";

export function AppShell({
  workspaces,
  workspace,
  role,
}: {
  workspaces: Workspace[];
  workspace: Workspace;
  role: Role;
}) {
  const [view, setView] = useState<View>("chat");
  const conversationId = useUiStore((s) => s.activeConversationId);
  // Borradores y diálogos abiertos no sobreviven a un cambio de workspace o de rol.
  const scope = `${workspace.id}:${role.key}`;

  return (
    <div className="flex h-screen flex-col">
      <TopBar workspaces={workspaces} workspace={workspace} />
      <div className="flex min-h-0 flex-1">
        <Sidebar key={scope} view={view} onViewChange={setView} />
        <main className="min-w-0 flex-1">
          {view === "chat" ? (
            <ChatView key={`${scope}:${conversationId}`} workspace={workspace} role={role} />
          ) : (
            <KnowledgeBase key={scope} workspace={workspace} role={role} />
          )}
        </main>
      </div>
    </div>
  );
}
