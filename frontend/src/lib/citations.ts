import type { ElementContent, Root } from "hast";

import { replaceTexts } from "@/lib/hast";

const MARKER = /\[(\d+(?:\s*,\s*\d+)*)\]/g;

/** Dentro de código el texto es literal, y un botón no puede ir dentro de un link. */
const SKIP = new Set(["code", "pre", "a"]);

/**
 * Separa un texto en tramos y marcadores de cita. `[1, 2]` equivale a `[1][2]`. Un grupo con algún
 * marcador sin fuente queda como texto: `[2026]` o `[10, 20]` pueden ser parte de la respuesta.
 */
export function splitCitations(text: string, known: ReadonlySet<number>): (string | number)[] {
  const parts: (string | number)[] = [];
  let start = 0;
  for (const match of text.matchAll(MARKER)) {
    const markers = match[1]!.split(",").map(Number);
    if (!markers.every((m) => known.has(m))) continue;
    if (match.index > start) parts.push(text.slice(start, match.index));
    parts.push(...markers);
    start = match.index + match[0].length;
  }
  if (start < text.length) parts.push(text.slice(start));
  return parts;
}

/** Plugin de rehype: convierte los marcadores en `<cite data-marker="n">`. */
export function rehypeCitations({ known }: { known: ReadonlySet<number> }) {
  return (tree: Root) =>
    replaceTexts(tree, SKIP, (node) => {
      const parts = splitCitations(node.value, known);
      if (!parts.some((p) => typeof p === "number")) return null;
      return parts.map((part): ElementContent =>
        typeof part === "string"
          ? { type: "text", value: part }
          : {
              type: "element",
              tagName: "cite",
              properties: { dataMarker: String(part) },
              children: [],
            },
      );
    });
}
