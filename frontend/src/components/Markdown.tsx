// A small, safe markdown subset for text blocks: #/##/### headings, paragraphs, - lists,
// **bold**, *italic*, [links](https://...) and in-page [links](#chapter) to a story's
// chapters and rows. Built as React elements, so no HTML in the owner's text is ever
// interpreted.
import type { ReactNode } from "react";

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\*\*([^*]+)\*\*|\*([^*]+)\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+|#[A-Za-z0-9_-]{1,40})\)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1]) out.push(<strong key={m.index}>{m[1]}</strong>);
    else if (m[2]) out.push(<em key={m.index}>{m[2]}</em>);
    else if (m[4].startsWith("#")) out.push(<a key={m.index} href={m[4]}>{m[3]}</a>);
    else out.push(<a key={m.index} href={m[4]} target="_blank" rel="noopener noreferrer">{m[3]}</a>);
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Markdown({ text }: { text: string }) {
  const blocks = text.replace(/\r/g, "").split(/\n{2,}/);
  return (
    <div className="markdown">
      {blocks.map((b, i) => {
        let lines = b.split("\n");
        const h = /^(#{1,3})\s+(.*)$/.exec(lines[0]);
        if (h) {
          const Tag = (["h2", "h3", "h4"] as const)[h[1].length - 1];
          const heading = <Tag key={`${i}h`}>{inline(h[2])}</Tag>;
          lines = lines.slice(1);
          if (!lines.length) return heading;
          return [heading, block(lines, i)];
        }
        return block(lines, i);
      })}
    </div>
  );
}

function block(lines: string[], i: number) {
  if (lines.every((l) => /^\s*[-*]\s+/.test(l)))
    return <ul key={i}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*[-*]\s+/, ""))}</li>)}</ul>;
  return <p key={i}>{lines.map((l, j) => <span key={j}>{j > 0 && <br />}{inline(l)}</span>)}</p>;
}
