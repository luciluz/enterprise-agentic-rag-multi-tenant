import type { ElementContent, Root, RootContent, Text } from "hast";

/**
 * Recorre los textos del árbol y reemplaza cada uno por los nodos que devuelve `replace`
 * (`null` lo deja como está). No entra en los elementos de `skip`.
 */
export function replaceTexts(
  root: Root,
  skip: ReadonlySet<string>,
  replace: (node: Text) => ElementContent[] | null,
): void {
  function visit(children: RootContent[]) {
    for (let i = 0; i < children.length; i++) {
      const node = children[i]!;
      if (node.type === "text") {
        const replacement = replace(node);
        if (replacement) {
          children.splice(i, 1, ...replacement);
          i += replacement.length - 1;
        }
      } else if (node.type === "element" && !skip.has(node.tagName)) {
        visit(node.children);
      }
    }
  }
  visit(root.children);
}
