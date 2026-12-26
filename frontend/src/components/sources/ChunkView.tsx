import { forwardRef } from "react";

import type { ViewChunk } from "@/api/types";
import { Markdown } from "@/components/ui/markdown";
import { cn } from "@/lib/cn";
import { rehypeHighlightQuote } from "@/lib/quotes";

/** Fragmento del texto extraído; el citado va resaltado, con su frase textual marcada. */
export const ChunkView = forwardRef<
  HTMLElement,
  { chunk: ViewChunk; focused: boolean; quote: string | null }
>(({ chunk, focused, quote }, ref) => (
  <article
    ref={ref}
    aria-current={focused || undefined}
    aria-label={focused ? "Fragmento citado" : undefined}
    className={cn(
      "rounded-md border border-transparent px-3 py-2",
      focused
        ? "border-amber-300 bg-amber-100/70 dark:border-amber-500/40 dark:bg-amber-500/10"
        : "text-muted-foreground",
    )}
  >
    <Markdown rehypePlugins={focused && quote ? [[rehypeHighlightQuote, { quote }]] : undefined}>
      {chunk.content}
    </Markdown>
  </article>
));
ChunkView.displayName = "ChunkView";
