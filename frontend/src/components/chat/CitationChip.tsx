import type { SourceRef } from "@/api/types";
import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/cn";
import { formatPages } from "@/lib/format";
import { useUiStore } from "@/stores/ui";

/** Marcador `[n]` de una respuesta: abre el fragmento citado en el inspector. */
export function CitationChip({ source }: { source: SourceRef }) {
  const openInspector = useUiStore((s) => s.openInspector);
  const active = useUiStore((s) => s.inspector?.chunkId === source.chunk_id);
  const pages = formatPages(source.page_start, source.page_end);

  return (
    <Tooltip
      content={
        <>
          <span className="block font-medium">{source.document_title}</span>
          <span className="block">
            {source.section_title}
            {pages && ` · ${pages}`}
          </span>
        </>
      }
    >
      <button
        type="button"
        aria-label={`Ver la fuente ${source.marker}: ${source.document_title}`}
        aria-pressed={active}
        className={cn(
          "citation-chip mx-0.5 inline-flex h-[1.125rem] min-w-[1.125rem] items-center justify-center rounded border border-accent-ws px-1 align-text-top text-[0.6875rem] leading-none font-semibold outline-none hover:bg-accent-ws hover:text-white focus-visible:ring-2 focus-visible:ring-ring",
          active && "bg-accent-ws text-white",
        )}
        onClick={() =>
          openInspector({
            documentId: source.document_id,
            chunkId: source.chunk_id,
            quote: source.quote_verified ? source.quote : null,
          })
        }
      >
        {source.marker}
      </button>
    </Tooltip>
  );
}
