import { useWorkspaceDialog } from "../workspaces/WorkspaceActivity";
import { ChevronDown, ChevronRight, Search } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import type { StructuredBlock } from "../types";
import { Sheet } from "../ui/Sheet";
import "../styles/result-cards.css";

const PREVIEW_ROWS = 2;
const PAGE_SIZE = 20;

function cellLevel(column: string, value: string) {
  if (/评分|均分/.test(column)) {
    const score = Number.parseFloat(value);
    if (!Number.isFinite(score) || score <= 0) return undefined;
    return score >= 9 ? "high" : score < 6 ? "low" : "mid";
  }
  if (column.includes("给分") && value && value !== "—") {
    return ["超好", "很好", "好"].includes(value) ? "high" : ["杀手", "很差", "差"].includes(value) ? "low" : "mid";
  }
}

function headlineIndex(columns: string[]) {
  for (const pattern of [/^课程(?:名称|名)?$/, /^教室$/, /^活动(?:名称)?$/, /^名称$/, /^班级\/教师$/, /^模块/]) {
    const index = columns.findIndex(column => pattern.test(column));
    if (index >= 0) return index;
  }
  return 0;
}

function summaryIndices(columns: string[], primary: number) {
  const preferred = columns.includes("适合原因") ? [/作业负担/, /评分|样本/] : [/教师/, /学分/, /评分|成绩|均分/, /给分|绩点/, /空闲时段|时间/, /状态/, /地点/];
  return columns.map((column, index) => ({ index, priority: preferred.findIndex(pattern => pattern.test(column)) }))
    .filter(item => item.index !== primary)
    .sort((a, b) => (a.priority < 0 ? 99 : a.priority) - (b.priority < 0 ? 99 : b.priority))
    .slice(0, 2).map(item => item.index);
}

function sourceLink(value: string) {
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

export function StructuredResult({ table, onAsk }: { table: StructuredBlock; onAsk?: (question: string) => void }) {
  const [open, setOpen] = useWorkspaceDialog();
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const returnFocus = useRef<HTMLElement | null>(null);
  const pendingQuestion = useRef<string | null>(null);
  const primary = headlineIndex(table.columns);
  const secondary = summaryIndices(table.columns, primary);
  const reasonIndex = table.columns.indexOf("适合原因");
  const discovery = table.source_tool === "recommend_courses" && reasonIndex >= 0;
  const filtered = useMemo(() => table.rows.map((row, index) => ({ row, index }))
    .filter(({ row }) => row.some(cell => cell.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))), [table.rows, query]);
  const provenance = [table.source_label, table.stale ? "缓存数据，尚未更新" : null].filter(Boolean).join(" · ");
  const metadata = (row: string[]) => secondary.filter(index => row[index] && row[index] !== "—").map(index => {
    const value = row[index];
    return <span key={index} data-level={cellLevel(table.columns[index], value)}>
      {table.columns[index].includes("学分") && !value.includes("学分") ? `${value} 学分` : value}
    </span>;
  });
  const openDetails = () => {
    returnFocus.current = document.activeElement as HTMLElement;
    setQuery(""); setLimit(PAGE_SIZE); setOpen(true);
  };

  return <>
    <section className="structured-table result-card" aria-label={table.title}>
      <header className="result-card__heading"><strong>{table.title}</strong><span>{table.rows.length} 条</span></header>
      {table.range_label && <p className="result-card__range">{table.range_label}</p>}
      <ul className="result-card__preview">
        {table.rows.slice(0, discovery ? 3 : PREVIEW_ROWS).map((row, index) => {
          const question = table.row_questions?.[index];
          const content = <><span className="result-card__name">{row[primary] || `结果 ${index + 1}`}</span>{discovery && row[reasonIndex] && <span className="result-card__reason">{row[reasonIndex]}</span>}<span className="result-card__meta">{metadata(row)}</span></>;
          return <li key={index}>{question && onAsk
            ? <button type="button" className="result-card__ask" aria-label={`点击追问：${question}`} onClick={() => onAsk(question)}>{content}<ChevronRight size={14} aria-hidden="true" /></button>
            : <div className="result-card__row">{content}</div>}</li>;
        })}
      </ul>
      {provenance && <p className={`result-card__source${table.stale ? " result-card__source--stale" : ""}`}>{provenance}</p>}
      <button type="button" className="result-card__open" aria-haspopup="dialog" aria-expanded={open} onClick={openDetails}>
        {`查看全部数据（${table.rows.length} 条）`}<ChevronRight size={15} aria-hidden="true" />
      </button>
    </section>
    <Sheet title={table.title} open={open} onOpenChange={setOpen} returnFocusRef={returnFocus}
      onCloseAutoFocus={(event) => {
        if (pendingQuestion.current && onAsk) {
          event.preventDefault();
          onAsk(pendingQuestion.current);
          pendingQuestion.current = null;
        }
      }}>
      <div className="result-details">
        <p className="result-details__context">{[table.range_label, provenance].filter(Boolean).join(" · ") || `共 ${table.rows.length} 条结果`}</p>
        {table.fetched_at && <p className="result-details__source">获取时间：{table.fetched_at}</p>}
        {table.rows.length > 6 && <label className="result-details__search"><Search size={16} aria-hidden="true" />
          <input type="search" aria-label="筛选结果" placeholder="搜索课程、教师或关键词" value={query} onChange={event => { setQuery(event.target.value); setLimit(PAGE_SIZE); }} />
        </label>}
        <p className="result-details__count" role="status">{query ? `找到 ${filtered.length} 条，共 ${table.rows.length} 条` : `共 ${table.rows.length} 条 · 点开查看详情`}</p>
        <div className="result-details__list">
          {filtered.slice(0, limit).map(({ row, index }) => <details className="result-detail" key={index}>
            <summary><span><strong>{row[primary] || `结果 ${index + 1}`}</strong><span className="result-card__meta">{metadata(row)}</span></span><ChevronDown size={16} aria-hidden="true" /></summary>
            <dl>{table.columns.map((column, cellIndex) => {
              if (cellIndex === primary) return null;
              const href = column === "评课来源" ? sourceLink(row[cellIndex] ?? "") : null;
              return <div key={cellIndex} className={(row[cellIndex]?.length ?? 0) > 60 ? "result-detail__long" : undefined}><dt>{column}</dt><dd data-level={cellLevel(column, row[cellIndex] ?? "")}>{href ? <a href={href} target="_blank" rel="noopener noreferrer">查看评课来源</a> : row[cellIndex] || "—"}</dd></div>;
            })}</dl>
            {table.row_questions?.[index] && onAsk && <button type="button" className="result-detail__ask" onClick={() => { pendingQuestion.current = table.row_questions![index]; setOpen(false); }}>继续追问这条结果<ChevronRight size={14} aria-hidden="true" /></button>}
          </details>)}
          {!filtered.length && <p className="result-details__empty">没有匹配的结果，换个关键词试试。</p>}
        </div>
        {filtered.length > limit && <button className="result-card__open" type="button" onClick={() => setLimit(value => value + PAGE_SIZE)}>继续显示（剩余 {filtered.length - limit} 条）<ChevronDown size={15} aria-hidden="true" /></button>}
        {!!(onAsk && table.actions?.length) && <div className="result-details__actions">{table.actions?.map((action, index) => <button type="button" key={index} onClick={() => { pendingQuestion.current = action.question; setOpen(false); }}>{action.label}<ChevronRight size={14} aria-hidden="true" /></button>)}</div>}
      </div>
    </Sheet>
  </>;
}
