import { ChevronDown, ChevronUp, ExternalLink, FileX, X } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { useDocumentView, useOriginalFile } from "@/api/queries";
import type { KbDocument, ViewChunk } from "@/api/types";
import { ChunkView } from "@/components/sources/ChunkView";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState } from "@/components/ui/state";
import { cn } from "@/lib/cn";
import { openOriginal } from "@/lib/files";
import { CONFIDENTIALITY_LABELS, formatPages } from "@/lib/format";
import { useUiStore, type InspectorTarget } from "@/stores/ui";

const FORMATS: Record<string, string> = {
  "application/pdf": "PDF",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "DOCX",
  "text/markdown": "MD",
  "text/plain": "TXT",
};

function DocumentHeader({ document, focus }: { document: KbDocument; focus?: ViewChunk }) {
  const location = [focus?.section_title, formatPages(focus?.page_start ?? null)].filter(Boolean);
  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-semibold">{document.title}</h3>
      <div className="flex flex-wrap gap-1">
        <Badge>{FORMATS[document.mime_type] ?? document.mime_type}</Badge>
        <Badge>{document.category}</Badge>
        <Badge
          className={cn(
            document.confidentiality === "confidential" &&
              "border-amber-500 text-amber-700 dark:text-amber-400",
          )}
        >
          {CONFIDENTIALITY_LABELS[document.confidentiality]}
        </Badge>
      </div>
      {location.length > 0 && (
        <p className="text-xs text-muted-foreground">{location.join(" · ")}</p>
      )}
    </div>
  );
}

function OpenOriginalButton({ document, page }: { document: KbDocument; page: number | null }) {
  const fetchFile = useOriginalFile();
  const [opening, setOpening] = useState(false);
  return (
    <Button
      variant="outline"
      disabled={opening}
      onClick={() => {
        setOpening(true);
        openOriginal(document, page, () => fetchFile(document.id))
          .catch((error: Error) => toast.error(error.message))
          .finally(() => setOpening(false));
      }}
    >
      Abrir original
      <ExternalLink />
    </Button>
  );
}

/** Panel lateral con el texto extraído del documento alrededor del fragmento citado (ADR-15). */
export function SourceInspector({ target }: { target: InspectorTarget }) {
  const close = useUiStore((s) => s.closeInspector);
  const view = useDocumentView(target.documentId, target.chunkId);
  const scroller = useRef<HTMLDivElement>(null);
  const focusRef = useRef<HTMLElement>(null);
  /** Posición del foco antes de cargar contexto anterior, para que no se mueva de lugar. */
  const anchor = useRef<number | null>(null);

  const chunks = useMemo(() => {
    const byId = new Map(view.data?.pages.flatMap((p) => p.chunks).map((c) => [c.id, c]));
    return [...byId.values()].sort((a, b) => a.index - b.index);
  }, [view.data]);
  const document = view.data?.pages[0]?.document;
  const focus = chunks.find((c) => c.id === target.chunkId);
  const loaded = focus !== undefined;
  const firstId = chunks[0]?.id;

  // Global, porque el foco suele seguir en el chat. Un diálogo abierto atiende antes su Escape.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) close();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [close]);

  useLayoutEffect(() => {
    const container = scroller.current;
    const article = focusRef.current;
    if (!loaded || !container || !article) return;
    const element = article.querySelector("mark") ?? article;
    // Deja a la vista algo del texto previo.
    const margin = container.clientHeight / 4;
    container.scrollTop +=
      element.getBoundingClientRect().top - container.getBoundingClientRect().top - margin;
  }, [loaded]);

  useLayoutEffect(() => {
    const article = focusRef.current;
    if (anchor.current === null || !scroller.current || !article) return;
    scroller.current.scrollTop += article.getBoundingClientRect().top - anchor.current;
    anchor.current = null;
  }, [firstId]);

  return (
    <aside
      aria-label="Fuente citada"
      className="absolute inset-y-0 right-0 z-20 flex w-[480px] max-w-full shrink-0 flex-col border-l bg-card max-lg:shadow-xl lg:static"
    >
      <header className="flex items-start gap-2 border-b p-4">
        <div className="min-w-0 flex-1">
          {document ? (
            <DocumentHeader document={document} focus={focus} />
          ) : (
            <h3 className="font-semibold">Fuente citada</h3>
          )}
        </div>
        <Button variant="ghost" size="icon-sm" aria-label="Cerrar la fuente" onClick={close}>
          <X />
        </Button>
      </header>

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto p-2 [overflow-anchor:none]">
        {view.isPending ? (
          <div className="flex flex-col gap-3 p-2" aria-label="Cargando fuente">
            <Skeleton className="h-20" />
            <Skeleton className="h-32" />
            <Skeleton className="h-20" />
          </div>
        ) : view.isError && !document ? (
          view.error instanceof ApiError && view.error.status === 404 ? (
            <EmptyState icon={<FileX />} title="La fuente ya no está disponible">
              El documento se borró, se volvió a indexar o cambiaron sus permisos.
            </EmptyState>
          ) : (
            <ErrorState error={view.error} onRetry={() => void view.refetch()} />
          )
        ) : (
          <div className="flex flex-col gap-1">
            {view.hasPreviousPage && (
              <Button
                variant="ghost"
                size="sm"
                disabled={view.isFetching}
                onClick={() => {
                  anchor.current = focusRef.current?.getBoundingClientRect().top ?? null;
                  void view.fetchPreviousPage();
                }}
              >
                <ChevronUp />
                Cargar contexto anterior
              </Button>
            )}
            {chunks.map((chunk) => {
              const focused = chunk.id === target.chunkId;
              return (
                <ChunkView
                  key={chunk.id}
                  ref={focused ? focusRef : undefined}
                  chunk={chunk}
                  focused={focused}
                  quote={target.quote}
                />
              );
            })}
            {view.hasNextPage && (
              <Button
                variant="ghost"
                size="sm"
                disabled={view.isFetching}
                onClick={() => void view.fetchNextPage()}
              >
                <ChevronDown />
                Cargar contexto siguiente
              </Button>
            )}
          </div>
        )}
      </div>

      {document && (
        <footer className="flex justify-end border-t p-3">
          <OpenOriginalButton document={document} page={focus?.page_start ?? null} />
        </footer>
      )}
    </aside>
  );
}
