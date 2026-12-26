import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { Toaster } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, queryKeys, useDocuments } from "@/api/queries";
import type { Workspace } from "@/api/types";
import { RoleSwitcher } from "@/components/workspace/RoleSwitcher";
import { useUiStore } from "@/stores/ui";

const workspace: Workspace = {
  id: "ws-1",
  slug: "distribuidora-sur",
  name: "Distribuidora del Sur",
  description: "",
  industry: "distribucion",
  accent_color: "#0f766e",
  is_demo: true,
  suggested_questions: [],
  roles: [
    { key: "vendedor", label: "Vendedor", rank: 1, can_manage_kb: false, color: "#0ea5e9" },
    { key: "direccion", label: "Dirección", rank: 3, can_manage_kb: true, color: "#8b5cf6" },
  ],
};

function DocumentsObserver() {
  useDocuments();
  return null;
}

/** Como en la app: la vista que consulta los documentos se remonta al cambiar de rol. */
function RemountingView() {
  const role = useUiStore((s) => s.role);
  return <DocumentsObserver key={role} />;
}

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockImplementation(async () =>
    Response.json([{ status: "ready" }, { status: "ready" }, { status: "pending" }]),
  );
  vi.stubGlobal("fetch", fetchMock);
  useUiStore.setState({
    workspaceId: workspace.id,
    role: "direccion",
    activeConversationId: "conv-1",
    inspector: { documentId: "doc-1", chunkId: 1, quote: null },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

describe("RoleSwitcher", () => {
  it("actualiza el store, descarta la conversación, invalida las queries y avisa", async () => {
    const client = createQueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={client}>
        <RoleSwitcher workspace={workspace} />
        <Toaster />
      </QueryClientProvider>,
    );

    await user.click(screen.getByRole("button", { name: "Cambiar de rol" }));
    await user.click(screen.getByRole("menuitemradio", { name: "Vendedor" }));

    expect(useUiStore.getState()).toMatchObject({
      role: "vendedor",
      activeConversationId: null,
      inspector: null,
    });
    expect(invalidate).toHaveBeenCalledWith();
    expect(await screen.findByText("2 documentos disponibles.")).toBeTruthy();
    expect(screen.getByText(/Ahora ves como/)).toBeTruthy();

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/workspaces/ws-1/documents");
    expect(new Headers(init?.headers).get("X-User-Role")).toBe("vendedor");
  });
});

describe("RoleSwitcher con la base de conocimiento abierta", () => {
  it("informa el conteo aunque la vista se remonte mientras carga", async () => {
    // Un conteo distinto: sonner conserva en memoria los avisos de los tests anteriores.
    fetchMock.mockImplementation(async () => Response.json([{ status: "ready" }]));
    const user = userEvent.setup();
    render(
      <StrictMode>
        <QueryClientProvider client={createQueryClient()}>
          <RoleSwitcher workspace={workspace} />
          <RemountingView />
          <Toaster />
        </QueryClientProvider>
      </StrictMode>,
    );

    await user.click(screen.getByRole("button", { name: "Cambiar de rol" }));
    await user.click(screen.getByRole("menuitemradio", { name: "Vendedor" }));

    expect(await screen.findByText("1 documento disponible.")).toBeTruthy();
  });
});

describe("query keys", () => {
  it("incluyen el workspace y el rol", () => {
    expect(queryKeys.documents("ws-1", "vendedor")).toEqual(["documents", "ws-1", "vendedor"]);
    expect(queryKeys.conversations("ws-1", "vendedor")).toEqual([
      "conversations",
      "ws-1",
      "vendedor",
    ]);
    expect(queryKeys.messages("ws-1", "vendedor", "c-1")).toEqual([
      "messages",
      "ws-1",
      "vendedor",
      "c-1",
    ]);
  });
});
