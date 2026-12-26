import type { ElementContent, Root, Text } from "hast";

import { replaceTexts } from "@/lib/hast";

const NOTHING = new Set<string>();

/** Letras y números en minúscula y sin acentos: la quote puede diferir en formato y puntuación. */
function fold(char: string): string {
  return char
    .normalize("NFD")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]/gu, "");
}

const foldText = (text: string) => Array.from(text, fold).join("");

/**
 * Plugin de rehype: marca con `<mark>` la frase citada, aunque cruce negritas o celdas de tabla. Si
 * no aparece literalmente no marca nada: el fragmento igual queda resaltado.
 */
export function rehypeHighlightQuote({ quote }: { quote: string }) {
  return (tree: Root) => {
    const needle = foldText(quote);
    if (!needle) return;

    // Texto comparable de todo el árbol y, por cada carácter, el nodo y la posición de origen.
    let haystack = "";
    const origins: { node: Text; start: number; end: number }[] = [];
    replaceTexts(tree, NOTHING, (node) => {
      let offset = 0;
      for (const char of node.value) {
        const folded = fold(char);
        for (let i = 0; i < folded.length; i++) {
          origins.push({ node, start: offset, end: offset + char.length });
        }
        haystack += folded;
        offset += char.length;
      }
      return null;
    });

    const found = haystack.indexOf(needle);
    if (found < 0) return;
    const ranges = new Map<Text, { start: number; end: number }>();
    for (const { node, start, end } of origins.slice(found, found + needle.length)) {
      ranges.set(node, { start: ranges.get(node)?.start ?? start, end });
    }

    // Los importes y porcentajes se marcan con su símbolo, que no participa de la comparación.
    for (const [node, range] of ranges) {
      if (node.value[range.start - 1] === "$") range.start -= 1;
      if (node.value[range.end] === "%") range.end += 1;
    }

    replaceTexts(tree, NOTHING, (node) => {
      const range = ranges.get(node);
      if (!range) return null;
      const text = (value: string): Text => ({ type: "text", value });
      const mark: ElementContent = {
        type: "element",
        tagName: "mark",
        properties: {},
        children: [text(node.value.slice(range.start, range.end))],
      };
      return [
        text(node.value.slice(0, range.start)),
        mark,
        text(node.value.slice(range.end)),
      ].filter((n) => n.type !== "text" || n.value !== "");
    });
  };
}
