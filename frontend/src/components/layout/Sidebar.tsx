import { ConversationList } from "@/components/chat/ConversationList";
import { KnowledgeSummary } from "@/components/layout/KnowledgeSummary";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export type View = "chat" | "knowledge";

export function Sidebar({
  view,
  onViewChange,
}: {
  view: View;
  onViewChange: (view: View) => void;
}) {
  return (
    <aside className="flex w-72 shrink-0 flex-col border-r bg-card">
      <Tabs
        value={view}
        onValueChange={(value) => onViewChange(value as View)}
        className="flex min-h-0 flex-1 flex-col gap-3 p-3"
      >
        <TabsList className="grid-flow-row grid-cols-[1fr_auto]">
          <TabsTrigger value="chat">Chats</TabsTrigger>
          <TabsTrigger value="knowledge">Base de conocimiento</TabsTrigger>
        </TabsList>
        <TabsContent value="chat" className="min-h-0 flex-1 overflow-y-auto">
          <ConversationList onOpen={() => onViewChange("chat")} />
        </TabsContent>
        <TabsContent value="knowledge" className="min-h-0 flex-1 overflow-y-auto">
          <KnowledgeSummary />
        </TabsContent>
      </Tabs>
    </aside>
  );
}
