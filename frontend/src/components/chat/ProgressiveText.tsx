import { useEffect, useMemo } from "react";
import type { Components } from "react-markdown";

import type { SourceRef } from "@/api/types";
import { CitationChip } from "@/components/chat/CitationChip";
import { Markdown } from "@/components/ui/markdown";
import { rehypeCitations } from "@/lib/citations";
import { rehypeReveal, revealTiming } from "@/lib/reveal";

/**
 * Respuesta en Markdown con sus citas. Mientras `revealing`, el texto aparece palabra por palabra;
 * los chips aparecen al completarse, y un click la completa de inmediato (C5).
 */
export function ProgressiveText({
  content,
  citations,
  revealing,
  onRevealed,
}: {
  content: string;
  citations: SourceRef[];
  revealing: boolean;
  onRevealed: () => void;
}) {
  const { stepMs, totalMs } = useMemo(() => revealTiming(content), [content]);

  useEffect(() => {
    if (!revealing) return;
    const timer = setTimeout(onRevealed, totalMs);
    return () => clearTimeout(timer);
  }, [revealing, totalMs, onRevealed]);

  const components = useMemo<Components>(() => {
    const sources = new Map(citations.map((c) => [String(c.marker), c]));
    return {
      cite: ({ node }) => {
        const source = sources.get(String(node?.properties.dataMarker));
        return source ? <CitationChip source={source} /> : null;
      },
    };
  }, [citations]);

  const known = new Set(citations.map((c) => c.marker));
  return (
    <div
      className={revealing ? "[&_.citation-chip]:invisible" : undefined}
      onClick={revealing ? onRevealed : undefined}
    >
      <Markdown
        components={components}
        rehypePlugins={[
          [rehypeCitations, { known }],
          ...(revealing ? [[rehypeReveal, { stepMs }] as [typeof rehypeReveal, object]] : []),
        ]}
      >
        {content}
      </Markdown>
    </div>
  );
}
