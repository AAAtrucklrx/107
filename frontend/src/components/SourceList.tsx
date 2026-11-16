import { ExternalLink, Globe2, ShieldCheck } from "lucide-react";
import type { Source } from "../types";

const levelLabels: Record<string, string> = {
  official_primary: "官方一手", reliable_independent: "独立可靠", general: "一般来源", unverified: "待核验",
  local: "校内资料", local_curated: "本地资料", personal_cache: "服务器个人缓存", course_cache: "服务器课程缓存", tool_cache: "缓存数据",
  tool: "校园服务", tool_result: "校园服务", realtime: "实时查询", cached: "缓存数据", school_api: "学校接口", young_live: "青春科大", jw: "教务系统",
};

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

function safeSourceUrl(value: string | null): string | undefined {
  if (!value || !/^https?:\/\//i.test(value)) return undefined;
  try {
    const url = new URL(value);
    return url.hostname && !url.username && !url.password ? url.href : undefined;
  } catch { return undefined; }
}

export function SourceList({ sources, sourceElementId }: { sources: Source[]; sourceElementId?: (id: string) => string }) {
  if (!sources.length) return null;
  return <ol className="source-list">
    {sources.map((source) => {
      const href = safeSourceUrl(source.display_url);
      const origin = source.institution || source.domain || (href ? new URL(href).hostname
        : ["web_page", "search_snippet"].includes(source.excerpt_kind ?? "") ? "公开网页" : "本地知识库");
      return <li key={source.source_id} className="source-item" id={sourceElementId?.(source.source_id)} tabIndex={-1}>
        <span className="source-item__number">{source.citation}</span>
        <div className="source-item__body">
          <div className="source-item__title">{source.title}</div>
          <div className="source-item__meta">
            <span><Globe2 size={12} aria-hidden="true" />{origin}</span>
            <span className={`source-level source-level--${source.level}`}><ShieldCheck size={12} aria-hidden="true" />{levelLabels[source.level] ?? "参考来源"}</span>
            <span>{({ valid: "有效", active: "已收录", cached: "缓存记录", current: "当前可用", expired: "已过期", unknown: "时效待核实", stale: "待更新", unavailable: "暂不可用", unverified: "待核验" }[source.validity] ?? "时效待核实")}</span>
          </div>
          {source.excerpt ? <>
            <small>{source.excerpt_kind === "search_snippet" ? "搜索摘要" : source.excerpt_kind === "local_chunk" ? "本次检索片段" : "网页摘录"}</small>
            <blockquote className="source-item__excerpt">{source.excerpt}{source.excerpt_truncated && <span>…（摘录已截取）</span>}</blockquote>
          </> : <p className="source-item__unavailable">{["tool_result", "tool_cache", "tool", "school_api", "realtime", "personal_cache", "course_cache", "young_live", "jw"].includes(source.level) ? "该来源为校园服务接口，结果见本次回答或数据卡。" : "此回答未保留原文片段。"}</p>}
          {(source.published_at || source.fetched_at) && <dl className="source-item__dates">
            {source.published_at && <div><dt>发布</dt><dd>{formatTime(source.published_at)}</dd></div>}
            {source.fetched_at && <div><dt>读取</dt><dd>{formatTime(source.fetched_at)}</dd></div>}
          </dl>}
          {href && <a className="source-item__link" href={href} target="_blank" rel="noopener noreferrer" aria-label={`查看原文：${source.title}`}>查看原文<ExternalLink size={13} aria-hidden="true" /></a>}
        </div>
      </li>;
    })}
  </ol>;
}
