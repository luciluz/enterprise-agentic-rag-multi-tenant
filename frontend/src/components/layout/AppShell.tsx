import { useEffect, useState } from "react";

import type { Role, Workspace } from "@/api/types";
import { ChatView } from "@/components/chat/ChatView";
import { KnowledgeBase } from "@/components/knowledge/KnowledgeBase";
import { Sidebar, type View } from "@/components/layout/Sidebar";
import { TopBar } from "@/components/layout/TopBar";
import { SourceInspector } from "@/components/sources/SourceInspector";
import { discardRuns } from "@/stores/chat";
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
  const inspector = useUiStore((s) => s.inspector);
  // Borradores, diálogos y turnos en curso no sobreviven a un cambio de workspace o de rol.
  const scope = `${workspace.id}:${role.key}`;

  useEffect(() => discardRuns, [scope]);

  return (
    <div className="flex h-screen flex-col">
      <TopBar workspaces={workspaces} workspace={workspace} />
      <div className="relative flex min-h-0 flex-1">
        <Sidebar key={scope} view={view} onViewChange={setView} />
        <main className="min-w-0 flex-1">
          {view === "chat" ? (
            <ChatView key={`${scope}:${conversationId}`} workspace={workspace} role={role} />
          ) : (
            <KnowledgeBase key={scope} workspace={workspace} role={role} />
          )}
        </main>
        {view === "chat" && inspector && (
          <SourceInspector key={`${scope}:${inspector.chunkId}`} target={inspector} />
        )}
      </div>
    </div>
  );
}
