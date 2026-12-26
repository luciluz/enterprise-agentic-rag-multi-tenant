import {
  QueryClient,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { toast } from "sonner";

import { apiFetch, apiFetchBlob, ApiError } from "@/api/client";
import type {
  Conversation,
  DocumentPatch,
  DocumentUpload,
  DocumentView,
  KbDocument,
  Workspace,
  WorkspaceCreate,
} from "@/api/types";
import { stopRun } from "@/stores/chat";
import { useUiStore } from "@/stores/ui";

/** Claves de cache. Todo lo que depende del rol lleva `[recurso, workspaceId, rol]`. */
export const queryKeys = {
  workspaces: () => ["workspaces"] as const,
  documents: (workspaceId: string, role: string) => ["documents", workspaceId, role] as const,
  documentView: (workspaceId: string, role: string, documentId: string, chunkId: number) =>
    ["document-view", workspaceId, role, documentId, chunkId] as const,
  conversations: (workspaceId: string, role: string) =>
    ["conversations", workspaceId, role] as const,
  messages: (workspaceId: string, role: string, conversationId: string) =>
    ["messages", workspaceId, role, conversationId] as const,
};

export const POLL_MS = 2000;

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 10_000,
        // Un 4xx no se arregla reintentando.
        retry: (count, error) =>
          count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      },
      mutations: {
        onError: (error) => toast.error(error.message),
      },
    },
  });
}

export function useWorkspaces() {
  return useQuery({
    queryKey: queryKeys.workspaces(),
    queryFn: ({ signal }) => apiFetch<Workspace[]>("/workspaces", { signal }),
  });
}

export function useCreateWorkspace() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: WorkspaceCreate) =>
      apiFetch<Workspace>("/workspaces", { method: "POST", body }),
    onSuccess: (created) => {
      // Se agrega ya mismo a la lista para poder seleccionarlo sin esperar el refetch.
      client.setQueryData<Workspace[]>(queryKeys.workspaces(), (list = []) => [...list, created]);
      void client.invalidateQueries({ queryKey: queryKeys.workspaces() });
    },
  });
}

/** Workspace y rol activos. Solo se usa dentro del shell, que garantiza que existen. */
export function useSession(): { workspaceId: string; role: string } {
  const workspaceId = useUiStore((s) => s.workspaceId);
  const role = useUiStore((s) => s.role);
  if (!workspaceId || !role) throw new Error("No hay un workspace y un rol activos.");
  return { workspaceId, role };
}

const documentsPath = (workspaceId: string) => `/workspaces/${workspaceId}/documents`;

export function documentsQuery(workspaceId: string, role: string) {
  return {
    queryKey: queryKeys.documents(workspaceId, role),
    // Sin `signal`: el aviso de cambio de rol comparte esta consulta con la vista, y si fuera
    // cancelable, el remontaje de la vista la abortaría y el aviso se quedaría sin el conteo.
    queryFn: () => apiFetch<KbDocument[]>(documentsPath(workspaceId), { role }),
  };
}

export const isIndexing = (document: KbDocument) =>
  document.status === "pending" || document.status === "processing";

export function useDocuments() {
  const { workspaceId, role } = useSession();
  return useQuery({
    ...documentsQuery(workspaceId, role),
    refetchInterval: (query) => (query.state.data?.some(isIndexing) ? POLL_MS : false),
  });
}

/** Invalida los documentos de todos los roles: un cambio de permisos afecta lo que ve cada uno. */
function useInvalidateDocuments(workspaceId: string) {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["documents", workspaceId] });
}

export function uploadForm(upload: DocumentUpload): FormData {
  const form = new FormData();
  form.append("file", upload.file);
  if (upload.title) form.append("title", upload.title);
  form.append("category", upload.category);
  for (const role of upload.allowed_roles) form.append("allowed_roles", role);
  form.append("confidentiality", upload.confidentiality);
  return form;
}

export function useUploadDocument() {
  const { workspaceId, role } = useSession();
  const invalidate = useInvalidateDocuments(workspaceId);
  return useMutation({
    mutationFn: (upload: DocumentUpload) =>
      apiFetch<KbDocument>(documentsPath(workspaceId), {
        method: "POST",
        body: uploadForm(upload),
        role,
      }),
    onSuccess: invalidate,
  });
}

export function useUpdateDocument() {
  const { workspaceId, role } = useSession();
  const invalidate = useInvalidateDocuments(workspaceId);
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: DocumentPatch }) =>
      apiFetch<KbDocument>(`${documentsPath(workspaceId)}/${id}`, {
        method: "PATCH",
        body: patch,
        role,
      }),
    onSuccess: invalidate,
  });
}

export function useDeleteDocument() {
  const { workspaceId, role } = useSession();
  const invalidate = useInvalidateDocuments(workspaceId);
  return useMutation({
    mutationFn: (id: string) =>
      apiFetch<void>(`${documentsPath(workspaceId)}/${id}`, { method: "DELETE", role }),
    onSuccess: invalidate,
  });
}

export function useReindexDocument() {
  const { workspaceId, role } = useSession();
  const invalidate = useInvalidateDocuments(workspaceId);
  return useMutation({
    mutationFn: (id: string) =>
      apiFetch<KbDocument>(`${documentsPath(workspaceId)}/${id}/reindex`, {
        method: "POST",
        role,
      }),
    onSuccess: invalidate,
  });
}

/** Fragmentos que se cargan a cada lado del foco. */
export const VIEW_WINDOW = 3;

/**
 * Texto extraído alrededor de un fragmento. Cada página se centra en el fragmento del borde de la
 * anterior, así que comparten algunos: quien las une tiene que descartar los repetidos.
 */
export function useDocumentView(documentId: string, chunkId: number) {
  const { workspaceId, role } = useSession();
  return useInfiniteQuery({
    queryKey: queryKeys.documentView(workspaceId, role, documentId, chunkId),
    queryFn: ({ pageParam, signal }) =>
      apiFetch<DocumentView>(
        `${documentsPath(workspaceId)}/${documentId}/view?focus_chunk=${pageParam}&window=${VIEW_WINDOW}`,
        { role, signal },
      ),
    initialPageParam: chunkId,
    getPreviousPageParam: (first) => (first.has_before ? first.chunks[0]?.id : undefined),
    getNextPageParam: (last) => (last.has_after ? last.chunks.at(-1)?.id : undefined),
  });
}

export function useOriginalFile() {
  const { workspaceId, role } = useSession();
  return (documentId: string) =>
    apiFetchBlob(`${documentsPath(workspaceId)}/${documentId}/file`, { role });
}

export const conversationsPath = (workspaceId: string) =>
  `/workspaces/${workspaceId}/conversations`;

export const createConversation = (workspaceId: string, role: string) =>
  apiFetch<Conversation>(conversationsPath(workspaceId), { method: "POST", role });

export function useConversations() {
  const { workspaceId, role } = useSession();
  return useQuery({
    queryKey: queryKeys.conversations(workspaceId, role),
    queryFn: ({ signal }) =>
      apiFetch<Conversation[]>(conversationsPath(workspaceId), { role, signal }),
  });
}

export function useDeleteConversation() {
  const { workspaceId, role } = useSession();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      apiFetch<void>(`${conversationsPath(workspaceId)}/${id}`, { method: "DELETE", role }),
    onSuccess: (_, id) => {
      stopRun(id);
      if (useUiStore.getState().activeConversationId === id) {
        useUiStore.getState().setActiveConversation(null);
      }
      return client.invalidateQueries({
        queryKey: queryKeys.conversations(workspaceId, role),
      });
    },
  });
}
