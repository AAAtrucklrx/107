import * as Tooltip from "@radix-ui/react-tooltip";
import type { Element, ElementContent, Root } from "hast";
import ReactMarkdown, { type Components, type ExtraProps } from "react-markdown";
import rehypeRaw from "rehype-raw";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { ExternalLink } from "lucide-react";
import { useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ComponentProps, type ReactNode } from "react";
import type { Claim, Source } from "../types";
import { realSources, SourcePreview } from "./SourceList";
import { AnswerEvidence } from "./AnswerEvidence";
import { CopyButton } from "./CopyButton";
import { MarkdownResultTable, TableCitationContext } from "./MarkdownResultTable";

interface RenderedAnswerProps {
  content: string;
  sources: Source[];
  claims?: Claim[];
  limitations?: string[];
  stages?: string[];
  children?: ReactNode;
}

function MarkdownPre({ node, children, ...props }: ComponentProps<"pre"> & ExtraProps) {
  const pre = useRef<HTMLPreElement>(null);
  const code = node?.children.length === 1 && node.children[0];
  if (!code || code.type !== "element" || code.tagName !== "code") return <pre {...props}>{children}</pre>;
  const classes = code.properties.className;
  const languageClass = Array.isArray(classes) && classes.find((name): name is string => typeof name === "string" && name.startsWith("language-"));
  const language = languageClass ? languageClass.slice("language-".length) : "纯文本";
  return <div className="answer-code">
    <div className="answer-code__header">
      <span className="answer-code__language">{language}</span>
      <CopyButton text={() => pre.current?.textContent ?? ""} label="复制代码" caption="复制" />
    </div>
    <pre {...props} ref={pre} tabIndex={0} aria-label="代码内容，可横向滚动">{children}</pre>
  </div>;
}

function AnswerLink({ href, children, className, ...props }: ComponentProps<"a"> & ExtraProps) {
  const external = typeof href === "string" && /^https?:\/\//i.test(href);
  const mergedClass = className ? `${className} answer-link` : "answer-link";
  return (
    <a
      {...props}
      href={href}
      className={mergedClass}
      target={external ? "_blank" : undefined}
      rel={external ? "noopener noreferrer" : undefined}
    >
      {children}
      {external && <ExternalLink className="answer-link__icon" size={12} aria-hidden="true" />}
    </a>
  );
}

// Keep component identity stable while streamed Markdown adds code and table rows.
const answerComponents: Components = { pre: MarkdownPre, table: MarkdownResultTable, a: AnswerLink };

const literalTags = new Set(["a", "pre", "code", "sup", "kbd", "samp", "script", "style", "textarea"]);

/** Mark parsed prose only. Markdown links, HTML attributes and unfinished code fences stay literal. */
function rehypeCitations(citations: Map<number, Source>) {
  function walk(element: Element) {
    if (literalTags.has(element.tagName)) return;
    element.children = element.children.flatMap((child): ElementContent[] => {
      if (child.type === "element") walk(child);
      if (child.type !== "text") return [child];
      const parts: ElementContent[] = [];
      let offset = 0;
      for (const match of child.value.matchAll(/\[(\d+)\]/g)) {
        if (!citations.has(Number(match[1]))) continue;
        if (match.index > offset) parts.push({ type: "text", value: child.value.slice(offset, match.index) });
        parts.push({ type: "element", tagName: "sup", properties: { className: ["cite"] }, children: [{ type: "text", value: match[1] }] });
        offset = match.index + match[0].length;
      }
      if (!parts.length) return [child];
      if (offset < child.value.length) parts.push({ type: "text", value: child.value.slice(offset) });
      return parts;
    });
  }
  return (tree: Root) => {
    if (!citations.size) return;
    for (const child of tree.children) {
      if (child.type === "element") walk(child);
    }
  };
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
    sup: function Citation({ children: marker, className }) {
      const followCitation = useContext(TableCitationContext);
      const citation = Number(String(marker));
      const source = className === "cite" ? citations.get(citation) : undefined;
      if (!source) return <sup className={className}>{marker}</sup>;
      return <sup className={className}><Tooltip.Root>
        <Tooltip.Trigger asChild>
          <button type="button" className="citation-link" aria-label={`查看来源 ${citation}`} onClick={() => followCitation(() => showSource(source.source_id))}>
            <span className="citation-link__number">{marker}</span>
          </button>
        </Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Content className="citation-preview" side="top" sideOffset={6} collisionPadding={12}>
            <SourcePreview source={source} />
          </Tooltip.Content>
        </Tooltip.Portal>
      </Tooltip.Root></sup>;
    },
  }), [citations, showSource]);
  return (
    <>
      {content && (
        <div className="markdown-body">
          <Tooltip.Provider delayDuration={300}>
            <ReactMarkdown
              remarkPlugins={[remarkGfm, remarkCallouts as unknown as typeof remarkGfm]}
              rehypePlugins={[rehypeRaw, [rehypeCitations, citations], [rehypeSanitize, answerSchema]]}
              components={components}
            >
              {content}
            </ReactMarkdown>
          </Tooltip.Provider>
        </div>
      )}
      {children}
      <AnswerEvidence sources={availableSources} claims={claims} limitations={limitations} stages={stages}
        cached={sources.some((source) => source.source_id === "semantic-cache")} open={open} onOpenChange={setOpen}
        sourceElementId={sourceElementId} onSource={showSource} />
    </>
  );
}
