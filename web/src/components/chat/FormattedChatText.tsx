import { Fragment, type ReactNode } from "react";
import { safeUrl } from "@/lib/safeUrl";

const INLINE_TOKEN_RE =
  /(https?:\/\/[^\s<>"')\]]+[^\s<>"')\].,;:!?]|\*\*[^*\n]+?\*\*|\*(?!\s)[^*\n]+?(?<!\s)\*)/g;

const UNORDERED_ITEM_RE = /^\s*(?:[-•]|\*(?!\*))\s+(.*)$/;
const ORDERED_ITEM_RE = /^\s*\d+[.)]\s+(.*)$/;

function renderInline(line: string, keyPrefix: string): ReactNode[] {
  const parts = line.split(INLINE_TOKEN_RE);
  return parts.map((part, idx) => {
    if (!part) return null;
    if (part.startsWith("http://") || part.startsWith("https://")) {
      const href = safeUrl(part);
      if (href) {
        return (
          <a
            key={`${keyPrefix}-a-${idx}`}
            href={href}
            target="_blank"
            rel="noopener noreferrer nofollow"
            className="underline underline-offset-2 break-words"
          >
            {part}
          </a>
        );
      }
      return <Fragment key={`${keyPrefix}-t-${idx}`}>{part}</Fragment>;
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={`${keyPrefix}-b-${idx}`} className="font-semibold">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return (
        <strong key={`${keyPrefix}-wb-${idx}`} className="font-semibold">
          {part.slice(1, -1)}
        </strong>
      );
    }
    return <Fragment key={`${keyPrefix}-t-${idx}`}>{part}</Fragment>;
  });
}

type Block =
  | { kind: "paragraph"; lines: string[] }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] };

function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  const rawParagraphs = text.replace(/\r\n/g, "\n").split(/\n{2,}/);

  for (const para of rawParagraphs) {
    const lines = para.split("\n").map((l) => l.trimEnd()).filter((l) => l.trim().length > 0);
    if (lines.length === 0) continue;

    let current: Block | null = null;
    const flush = () => {
      if (current) {
        blocks.push(current);
        current = null;
      }
    };

    for (const line of lines) {
      const ulMatch = UNORDERED_ITEM_RE.exec(line);
      if (ulMatch) {
        if (!current || current.kind !== "ul") {
          flush();
          current = { kind: "ul", items: [] };
        }
        current.items.push(ulMatch[1]);
        continue;
      }

      const olMatch = ORDERED_ITEM_RE.exec(line);
      if (olMatch) {
        if (!current || current.kind !== "ol") {
          flush();
          current = { kind: "ol", items: [] };
        }
        current.items.push(olMatch[1]);
        continue;
      }

      if (!current || current.kind !== "paragraph") {
        flush();
        current = { kind: "paragraph", lines: [] };
      }
      current.lines.push(line);
    }
    flush();
  }

  return blocks;
}

/**
 * Safely renders structured chat messages (paragraphs, bulleted/numbered lists,
 * **bold** emphasis, and clickable http(s) links) without dangerouslySetInnerHTML.
 */
export function FormattedChatText({
  text,
  className = "",
}: {
  text: string;
  className?: string;
}) {
  const blocks = parseBlocks(text);
  if (blocks.length === 0) {
    return <span className={className}>{text}</span>;
  }

  return (
    <div className={`space-y-2 leading-relaxed break-words ${className}`.trim()}>
      {blocks.map((block, bIdx) => {
        if (block.kind === "ul") {
          return (
            <ul key={`b-${bIdx}`} className="my-1 list-disc space-y-1 pl-4">
              {block.items.map((item, iIdx) => (
                <li key={`b-${bIdx}-li-${iIdx}`}>
                  {renderInline(item, `b-${bIdx}-li-${iIdx}`)}
                </li>
              ))}
            </ul>
          );
        }
        if (block.kind === "ol") {
          return (
            <ol key={`b-${bIdx}`} className="my-1 list-decimal space-y-1 pl-4">
              {block.items.map((item, iIdx) => (
                <li key={`b-${bIdx}-li-${iIdx}`}>
                  {renderInline(item, `b-${bIdx}-li-${iIdx}`)}
                </li>
              ))}
            </ol>
          );
        }
        return (
          <p key={`b-${bIdx}`}>
            {block.lines.map((line, lIdx) => (
              <Fragment key={`b-${bIdx}-l-${lIdx}`}>
                {lIdx > 0 && <br />}
                {renderInline(line, `b-${bIdx}-l-${lIdx}`)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}
