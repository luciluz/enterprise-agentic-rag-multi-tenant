import type { ComponentProps } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

// Con un solo `~` como tachado, "~$500 a ~$600" saldría tachado.
const REMARK_PLUGINS: ComponentProps<typeof ReactMarkdown>["remarkPlugins"] = [
  [remarkGfm, { singleTilde: false }],
];

// Una imagen remota escrita por un documento o por el modelo filtraría datos con solo mostrarse.
const DISALLOWED = ["img"];

const BASE: Components = {
  a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
  table: ({ node: _node, ...props }) => (
    <div className="overflow-x-auto">
      <table {...props} />
    </div>
  ),
};

export function Markdown({
  children,
  rehypePlugins,
  components,
}: {
  children: string;
  rehypePlugins?: ComponentProps<typeof ReactMarkdown>["rehypePlugins"];
  components?: Components;
}) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={rehypePlugins}
        disallowedElements={DISALLOWED}
        components={{ ...BASE, ...components }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
