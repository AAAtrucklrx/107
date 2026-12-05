import { ExternalLink } from "lucide-react";
import { parseSourceUrl } from "../lib/sourceUrl";
import type { Source } from "../types";

const levelLabels: Record<string, string> = {
  official_primary: "官方一手", reliable_independent: "独立可靠", general: "一般来源", unverified: "待核验",
  local: "校内资料", local_curated: "本地资料", personal_cache: "服务器个人缓存", course_cache: "服务器课程缓存", tool_cache: "缓存数据",
  tool: "校园服务", tool_result: "校园服务", realtime: "实时查询", cached: "缓存数据", school_api: "学校接口", young_live: "青春科大", jw: "教务系统",
};

const validityLabels: Record<string, string> = {
  valid: "有效", active: "已收录", cached: "缓存记录", current: "当前可用", expired: "已过期",
  unknown: "时效待核实", stale: "待更新", unavailable: "暂不可用", unverified: "待核验",
};
const excerptLabels: Record<string, string> = { search_snippet: "搜索摘要", local_chunk: "本次检索片段", web_page: "网页摘录" };
const serviceLevels = new Set(["tool_result", "tool_cache", "tool", "school_api", "realtime", "personal_cache", "course_cache", "young_live", "jw"]);

function formatTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat("zh-CN", {
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  }).format(date);
}

export function realSources(sources: Source[]): Source[] {
  return sources.filter((source, index) => source.source_id !== "semantic-cache" && source.source_id !== "s-ai-search"
    && sources.findIndex((item) => item.source_id === source.source_id) === index);
}

function sourceMetadata(source: Source) {
  const url = parseSourceUrl(source.display_url);
  const service = serviceLevels.has(source.level);
  const local = source.excerpt_kind === "local_chunk" || source.level === "local_curated" || source.level === "local";
  const linkOnly = source.excerpt_kind === "link_only";
  const web = linkOnly || source.excerpt_kind === "web_page" || source.excerpt_kind === "search_snippet";
  const origin = source.institution || source.domain || url?.hostname
    || (service ? "校园服务接口" : web ? "公开网页" : local ? "本地知识库" : "机构未注明");
  const missingExcerpt = linkOnly ? "本次仅取得标题和链接，未取得正文。"
    : service ? "该来源为校园服务接口，结果见本次回答或数据卡。" : "此回答未保留原文片段。";
  return { href: url?.href, origin, missingExcerpt };
}

function SourceLevel({ level }: { level: string }) {
  return <span className="source-level" data-level={level}>{Object.prototype.hasOwnProperty.call(levelLabels, level) ? levelLabels[level] : "参考来源"}</span>;
}

export function SourcePreview({ source }: { source: Source }) {
  const { origin, missingExcerpt } = sourceMetadata(source);
  const excerpt = Array.from(source.excerpt?.trim().replace(/\s+/g, " ") ?? "");
  const summary = excerpt.slice(0, 96).join("");
  return <>
    <strong className="citation-preview__title">{source.title}</strong>
    <span className="citation-preview__meta"><span className="source-origin">{origin}</span><SourceLevel level={source.level} /></span>
    <span className="citation-preview__excerpt">{excerpt.length ? summary : missingExcerpt}{(excerpt.length > 96 || (!!summary && source.excerpt_truncated)) && "…"}</span>
  </>;
}

export function SourceList({ sources, sourceElementId }: { sources: Source[]; sourceElementId?: (id: string) => string }) {
  if (!sources.length) return null;
  return <ol className="source-list">
    {sources.map((source) => {
      const { href, origin, missingExcerpt } = sourceMetadata(source);
      return <li key={source.source_id} className="source-item" id={sourceElementId?.(source.source_id)} tabIndex={-1}>
        <div className="source-item__heading">
          <span className="source-item__number">{source.citation}</span>
          <strong className="source-item__title">{source.title}</strong>
        </div>
        <div className="source-item__meta">
          <span className="source-origin">{origin}</span>
          <SourceLevel level={source.level} />
          <span>{Object.prototype.hasOwnProperty.call(validityLabels, source.validity) ? validityLabels[source.validity] : "时效待核实"}</span>
        </div>
        {source.excerpt ? <div className="source-item__passage">
          <small>{source.excerpt_kind && Object.prototype.hasOwnProperty.call(excerptLabels, source.excerpt_kind) ? excerptLabels[source.excerpt_kind] : "来源摘录"}</small>
          <blockquote className="source-item__excerpt">{source.excerpt}{source.excerpt_truncated && <span>…（摘录已截取）</span>}</blockquote>
        </div> : <p className="source-item__unavailable">{missingExcerpt}</p>}
        {(source.published_at || source.fetched_at || href) && <div className="source-item__footer">
          {(source.published_at || source.fetched_at) && <dl className="source-item__dates">
            {source.published_at && <div><dt>发布</dt><dd><time dateTime={source.published_at}>{formatTime(source.published_at)}</time></dd></div>}
            {source.fetched_at && <div><dt>读取</dt><dd><time dateTime={source.fetched_at}>{formatTime(source.fetched_at)}</time></dd></div>}
          </dl>}
          {href && <a className="source-item__link" href={href} target="_blank" rel="noopener noreferrer" aria-label={`查看原文：${source.title}`}>查看原文<ExternalLink size={13} aria-hidden="true" /></a>}
        </div>}
      </li>;
    })}
  </ol>;
}
