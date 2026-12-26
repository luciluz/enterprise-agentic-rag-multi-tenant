import { create } from "zustand";
import { persist } from "zustand/middleware";

export type Theme = "light" | "dark";

export interface InspectorTarget {
  documentId: string;
  chunkId: number;
  quote: string | null;
}

interface UiState {
  workspaceId: string | null;
  role: string | null;
  theme: Theme;
  activeConversationId: string | null;
  inspector: InspectorTarget | null;
  /** Cambia de workspace; la conversación y el inspector son del anterior y se descartan. */
  setWorkspace: (workspaceId: string, role: string) => void;
  /** Cambiar de rol abre un chat nuevo (ADR-13). */
  setRole: (role: string) => void;
  toggleTheme: () => void;
  /** Abre otra conversación; el inspector mostraba una fuente de la anterior. */
  setActiveConversation: (conversationId: string | null) => void;
  openInspector: (target: InspectorTarget) => void;
  closeInspector: () => void;
}

const systemTheme = (): Theme =>
  window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";

export const useUiStore = create<UiState>()(
  persist(
    (set) => ({
      workspaceId: null,
      role: null,
      theme: systemTheme(),
      activeConversationId: null,
      inspector: null,
      setWorkspace: (workspaceId, role) =>
        set({ workspaceId, role, activeConversationId: null, inspector: null }),
      setRole: (role) => set({ role, activeConversationId: null, inspector: null }),
      toggleTheme: () => set((s) => ({ theme: s.theme === "dark" ? "light" : "dark" })),
      setActiveConversation: (activeConversationId) =>
        set({ activeConversationId, inspector: null }),
      openInspector: (inspector) => set({ inspector }),
      closeInspector: () => set({ inspector: null }),
    }),
    {
      name: "copiloto-ui",
      partialize: ({ workspaceId, role, theme }) => ({ workspaceId, role, theme }),
    },
  ),
);

/** Indica si el contexto sigue siendo el mismo (para descartar respuestas que llegan tarde). */
export function isCurrentContext(workspaceId: string, role: string): boolean {
  const state = useUiStore.getState();
  return state.workspaceId === workspaceId && state.role === role;
}
