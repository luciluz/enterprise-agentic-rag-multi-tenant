import type { Element, ElementContent, Root, RootContent } from "hast";

const WORD_MS = 25;
/** Las respuestas largas se aceleran para no hacer esperar. */
const MAX_TOTAL_MS = 8000;

/** Tienen marcas propias (viñetas, bordes) que deben aparecer junto con su primera palabra. */
const BLOCKS = new Set(["li", "blockquote", "pre", "table", "tr", "hr"]);

const isWord = (token: string) => /\S/.test(token);

export function revealTiming(markdown: string): { stepMs: number; totalMs: number } {
  // Los tokens sin letras ni números suelen ser sintaxis de Markdown, que no se ve.
  const words = markdown.split(/\s+/).filter((t) => /[\p{L}\p{N}]/u.test(t)).length;
  const stepMs = Math.min(WORD_MS, MAX_TOTAL_MS / Math.max(words, 1));
  return { stepMs, totalMs: words * stepMs };
}

/**
 * Plugin de rehype: cada palabra aparece con un retraso creciente. El texto completo está en el DOM
 * desde el principio, así que el layout no se mueve y el Markdown nunca se ve a medio cerrar.
 */
export function rehypeReveal({ stepMs }: { stepMs: number }) {
  return (tree: Root) => {
    let index = 0;
    const delay = () => ({
      className: ["reveal"],
      style: `animation-delay:${Math.round(index * stepMs)}ms`,
    });

    function visit<T extends RootContent | ElementContent>(children: T[]): T[] {
      return children.flatMap((node): T[] => {
        if (node.type === "text") {
          if (!isWord(node.value)) return [node];
          return node.value
            .split(/(\s+)/)
            .filter((token) => token !== "")
            .map((token) => {
              const text = { type: "text", value: token } as const;
              if (!isWord(token)) return text as unknown as T;
              const word: Element = {
                type: "element",
                tagName: "span",
                properties: delay(),
                children: [text],
              };
              index += 1;
              return word as T;
            });
        }
        if (node.type === "element") {
          if (BLOCKS.has(node.tagName)) node.properties = { ...node.properties, ...delay() };
          node.children = visit(node.children);
        }
        return [node];
      });
    }
    tree.children = visit(tree.children);
  };
}
