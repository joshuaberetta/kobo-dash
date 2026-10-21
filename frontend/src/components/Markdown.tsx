// A small, safe markdown subset for text blocks: #/##/### headings, paragraphs, - lists,
// **bold**, *italic*, [links](https://...) and in-page [links](#chapter) to a story's
// chapters, rows and steps. Built as React elements, so no HTML in the owner's text is
// ever interpreted. With `token`, narratives' {{placeholders}} and
// [[citations]] become what it renders for them.
import type { ReactNode } from "react";

export type TokenRender = (kind: "value" | "cite", key: string, at: number) => ReactNode;

const BASIC = String.raw`\*\*([^*]+)\*\*|\*([^*]+)\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+|#[A-Za-z0-9_-]{1,40})\)`;
const TOKENS = String.raw`\{\{\s*([^{}]*?)\s*\}\}|\[\[\s*([^\[\]]*?)\s*\]\]`;

function inline(text: string, token?: TokenRender): ReactNode[] {
  const out: ReactNode[] = [];
  // Tokens first, so a citation's [[...]] isn't read as a link's [...].
  const re = token ? new RegExp(`${TOKENS}|${BASIC}`, "g") : new RegExp(BASIC, "g");
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const [bold, italic, label, href] = token ? m.slice(3, 7) : m.slice(1, 5);
    if (token && m[1] !== undefined) out.push(token("value", m[1], m.index));
    else if (token && m[2] !== undefined) out.push(token("cite", m[2], m.index));
    else if (bold) out.push(<strong key={m.index}>{inline(bold, token)}</strong>);
    else if (italic) out.push(<em key={m.index}>{inline(italic, token)}</em>);
    else if (href.startsWith("#")) out.push(<a key={m.index} href={href}>{label}</a>);
    else out.push(<a key={m.index} href={href} target="_blank" rel="noopener noreferrer">{label}</a>);
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Markdown({ text, token }: { text: string; token?: TokenRender }) {
  const blocks = text.replace(/\r/g, "").split(/\n{2,}/);
  return (
    <div className="markdown">
      {blocks.map((b, i) => {
        let lines = b.split("\n");
        const h = /^(#{1,3})\s+(.*)$/.exec(lines[0]);
        if (h) {
          const Tag = (["h2", "h3", "h4"] as const)[h[1].length - 1];
          const heading = <Tag key={`${i}h`}>{inline(h[2], token)}</Tag>;
          lines = lines.slice(1);
          if (!lines.length) return heading;
          return [heading, block(lines, i, token)];
        }
        return block(lines, i, token);
      })}
    </div>
  );
}

function block(lines: string[], i: number, token?: TokenRender) {
  if (lines.every((l) => /^\s*[-*]\s+/.test(l)))
    return <ul key={i}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*[-*]\s+/, ""), token)}</li>)}</ul>;
  return <p key={i}>{lines.map((l, j) => <span key={j}>{j > 0 && <br />}{inline(l, token)}</span>)}</p>;
}
