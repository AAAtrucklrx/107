import ReactMarkdown, { type Components } from "react-markdown";
import rehypeRaw from "rehype-raw";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { useCallback, useEffect, useId, useMemo, useState, type ReactNode } from "react";
import type { Claim, Source } from "../types";
import { realSources } from "./SourceList";
import { AnswerEvidence } from "./AnswerEvidence";
import { MarkdownResultTable } from "./MarkdownResultTable";

interface RenderedAnswerProps {
  content: string;
  sources: Source[];
  claims?: Claim[];
  limitations?: string[];
  stages?: string[];
  children?: ReactNode;
}

// Keep component identity stable while streamed Markdown adds more table rows.
const answerComponents: Components = { table: MarkdownResultTable };

/** 把正文中的引用标记 [n] 渲染为药丸角标；fenced/inline 代码内不替换。 */
function withCitePills(content: string, citations: Map<number, Source>): string {
  return content
    .split(/(```[\s\S]*?```|`[^`\n]*`)/g)
    .map((part, index) => {
      if (index % 2 === 1) return part;
      return part.replace(/\[(\d{1,2})\](?!\()/g, (match, num: string) => citations.has(Number(num)) ? `<sup class="cite">${num}</sup>` : match);
    })
    .join("");
}

/** GitHub Alerts 语法的语义类型；颜色映射见 index.css（遵循「一色一义」）。 */
const CALLOUT_KINDS = new Set(["NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION"]);

// Answers and retrieved sources are untrusted HTML, including inside the native WebView.
// Keep the supported presentation vocabulary without frames, forms, scripts or inline styles.
const blockedTags = new Set(["script", "style", "iframe", "form", "input", "button", "object", "embed", "svg", "math", "link", "meta", "base", "video", "audio", "source"]);
const answerSchema = {
  ...defaultSchema,
  tagNames: defaultSchema.tagNames?.filter((tag) => !blockedTags.has(tag)),
  strip: [...(defaultSchema.strip ?? []), ...blockedTags],
  attributes: {
    ...defaultSchema.attributes,
    sup: [...(defaultSchema.attributes?.sup ?? []), ["className", "cite"]],
    blockquote: [
      ...(defaultSchema.attributes?.blockquote ?? []),
      ["className", "callout", ...[...CALLOUT_KINDS].map((kind) => `callout--${kind.toLowerCase()}`)],
      ["dataCallout", ...CALLOUT_KINDS],
    ],
  },
  protocols: { ...defaultSchema.protocols, href: ["https", "http", "mailto"], src: ["https", "http"] },
};

type MdastNode = {
  type?: string;
  value?: string;
  children?: MdastNode[];
  data?: { hProperties?: Record<string, unknown> };
};

/** 把 `> [!NOTE] …` 标记为语义提示块（自称"注意/警告/风险/重要/提示"）。
 *
 * 自带实现、**不引入新依赖**：遍历 mdast 给 blockquote 挂上 class 与 data 属性，
 * 颜色、图标、文字标签全部由 CSS 提供——图标+文字保证**不依赖颜色**也能读懂（WCAG 1.4.1）。
 * 只剥离 `[!类型]` 标记本身，块内其余内容（加粗、引用编号 `[n]` 等）照常渲染。 */
function remarkCallouts() {
  const walk = (node: MdastNode): void => {
    if (!Array.isArray(node.children)) return;
    for (const child of node.children) {
      if (child.type === "blockquote") {
        const paragraph = child.children?.[0];
        const text = paragraph?.children?.[0];
        if (paragraph?.type === "paragraph" && text?.type === "text" && typeof text.value === "string") {
          const matched = /^\[!(\w+)\]\s*\n?/.exec(text.value);
          const kind = matched?.[1]?.toUpperCase();
          if (matched && kind && CALLOUT_KINDS.has(kind)) {
            text.value = text.value.slice(matched[0].length);
            child.data = {
              ...(child.data ?? {}),
              hProperties: {
                ...(child.data?.hProperties ?? {}),
                className: ["callout", `callout--${kind.toLowerCase()}`],
                "data-callout": kind,
              },
            };
          }
        }
      }
      walk(child);
    }
  };
  return (tree: MdastNode): void => walk(tree);
}

export function RenderedAnswer({ content, sources, claims = [], limitations = [], stages = [], children }: RenderedAnswerProps) {
  const [open, setOpen] = useState(false);
  const [focusRequest, setFocusRequest] = useState<{ sourceId: string; version: number } | null>(null);
  const idPrefix = useId();
  const sourceElementId = useCallback((sourceId: string) => `${idPrefix}-source-${encodeURIComponent(sourceId)}`, [idPrefix]);
  const availableSources = useMemo(() => realSources(sources), [sources]);
  const citations = useMemo(() => {
    const result = new Map<number, Source>();
    for (const source of availableSources) {
      const citation = Number(source.citation);
      // Ambiguous or missing numbering must not navigate to an arbitrary source.
      if (Number.isInteger(citation) && citation > 0 && availableSources.filter((item) => Number(item.citation) === citation).length === 1) result.set(citation, source);
    }
    return result;
  }, [availableSources]);
  const showSource = useCallback((sourceId: string) => {
    setOpen(true);
    setFocusRequest((previous) => ({ sourceId, version: (previous?.version ?? 0) + 1 }));
  }, []);
  useEffect(() => {
    if (!open || !focusRequest) return;
    const element = document.getElementById(sourceElementId(focusRequest.sourceId));
    element?.focus({ preventScroll: true });
    element?.scrollIntoView?.({ block: "nearest", behavior: "instant" });
    setFocusRequest(null);
  }, [open, focusRequest, sourceElementId]);
  const components = useMemo<Components>(() => ({
    ...answerComponents,
    sup: ({ children: marker, className }) => {
      const citation = Number(String(marker));
      const source = className === "cite" ? citations.get(citation) : undefined;
      return <sup className={className}>{source ? <button type="button" className="citation-link" aria-label={`查看来源 ${citation}`} onClick={() => showSource(source.source_id)}>{marker}</button> : marker}</sup>;
    },
  }), [citations, showSource]);
  return (
    <>
      {content && (
        <div className="markdown-body">
          <ReactMarkdown
            remarkPlugins={[remarkGfm, remarkCallouts as unknown as typeof remarkGfm]}
            rehypePlugins={[rehypeRaw, [rehypeSanitize, answerSchema]]}
            components={components}
          >
            {withCitePills(content, citations)}
          </ReactMarkdown>
        </div>
      )}
      {children}
      <AnswerEvidence sources={availableSources} claims={claims} limitations={limitations} stages={stages}
        cached={sources.some((source) => source.source_id === "semantic-cache")} open={open} onOpenChange={setOpen}
        sourceElementId={sourceElementId} onSource={showSource} />
    </>
  );
}
