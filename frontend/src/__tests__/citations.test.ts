import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Markdown } from "@/components/ui/markdown";
import { rehypeCitations, splitCitations } from "@/lib/citations";
import { rehypeHighlightQuote } from "@/lib/quotes";
import { rehypeReveal, revealTiming } from "@/lib/reveal";

const known = new Set([1, 2, 12]);
const render = (children: string, plugin: [unknown, object]) =>
  renderToStaticMarkup(createElement(Markdown, { children, rehypePlugins: [plugin as never] }));
const cite = (n: number) => `<cite data-marker="${n}"></cite>`;

describe("splitCitations", () => {
  it.each([
    ["Sí [1].", ["Sí ", 1, "."]],
    ["Sí [1][2]", ["Sí ", 1, 2]],
    ["Ver [12]", ["Ver ", 12]],
    ["Ver [1, 2] y más", ["Ver ", 1, 2, " y más"]],
    ["Sin citas", ["Sin citas"]],
  ])("separa los marcadores de %j", (text, expected) => {
    expect(splitCitations(text, known)).toEqual(expected);
  });

  it("deja como texto los marcadores sin fuente", () => {
    expect(splitCitations("Lista [2026] y [1, 9]", known)).toEqual(["Lista [2026] y [1, 9]"]);
  });
});

describe("rehypeCitations", () => {
  it("reemplaza dentro del formato y de las tablas", () => {
    expect(render("**Sí [1]**[2]", [rehypeCitations, { known }])).toContain(
      `<strong>Sí ${cite(1)}</strong>${cite(2)}`,
    );
    expect(render("| a |\n| - |\n| x [1] |", [rehypeCitations, { known }])).toContain(
      `<td>x ${cite(1)}</td>`,
    );
  });

  it("no reemplaza dentro de código ni de links", () => {
    const html = render("`a[1]`\n\n```\nb[1]\n```\n\n[c [1]](https://example.com)", [
      rehypeCitations,
      { known },
    ]);
    expect(html).not.toContain("<cite");
    expect(html).toContain("a[1]");
    expect(html).toContain("b[1]");
  });
});

describe("Markdown", () => {
  it("no carga imágenes, que podrían filtrar datos a un servidor externo", () => {
    expect(render("![x](https://example.com/p.png)", [rehypeCitations, { known }])).not.toContain(
      "<img",
    );
  });
});

describe("rehypeHighlightQuote", () => {
  it("marca la frase aunque difiera en formato, acentos y mayúsculas", () => {
    expect(
      render("Tiene un **plazo máximo** de 10 días.", [
        rehypeHighlightQuote,
        { quote: "Plazo maximo de 10 dias" },
      ]),
    ).toContain("<strong><mark>plazo máximo</mark></strong> <mark>de 10 días</mark>.");
  });

  it("cruza celdas de una tabla", () => {
    const html = render("| SKU | Precio | Dto |\n| - | - | - |\n| LIM-1 | $500 | 5% |", [
      rehypeHighlightQuote,
      { quote: "LIM-1 | $500 | 5%" },
    ]);
    expect(html).toContain("<td><mark>LIM-1</mark></td>");
    expect(html).toContain("<td><mark>$500</mark></td>");
    expect(html).toContain("<td><mark>5%</mark></td>");
  });

  it("no marca nada si la frase no está", () => {
    expect(render("Otro texto", [rehypeHighlightQuote, { quote: "nada que ver" }])).not.toContain(
      "<mark",
    );
  });
});

describe("rehypeReveal", () => {
  it("escalona las palabras y conserva el texto completo", () => {
    const html = render("Hola **qué** tal", [rehypeReveal, { stepMs: 25 }]);
    expect(html.match(/animation-delay:\d+ms/g)).toEqual([
      "animation-delay:0ms",
      "animation-delay:25ms",
      "animation-delay:50ms",
    ]);
    expect(html.replace(/<[^>]+>/g, "")).toBe("Hola qué tal");
  });

  it("limita la duración de las respuestas largas", () => {
    expect(revealTiming("uno dos").totalMs).toBe(50);
    expect(revealTiming("palabra ".repeat(1000)).totalMs).toBe(8000);
  });
});
