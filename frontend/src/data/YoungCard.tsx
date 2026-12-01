import { useWorkspaceActive } from "../workspaces/WorkspaceActivity";
import { useEffect, type CSSProperties } from "react";
import { RefreshCw } from "lucide-react";
import { usePersonalData } from "./PersonalDataProvider";
import type { SessionPayload, YoungOverview, YoungSectionState } from "../types";
import "../styles/young-overview.css";

const DIMENSIONS = [
  { key: "virtue", name: "德", x: 180, y: 22, anchor: "middle" },
  { key: "wisdom", name: "智", x: 304, y: 98, anchor: "middle" },
  { key: "body", name: "体", x: 288, y: 280, anchor: "middle" },
  { key: "pretty", name: "美", x: 72, y: 280, anchor: "middle" },
  { key: "work", name: "劳", x: 56, y: 98, anchor: "middle" },
] as const;
const validMetric = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value) && value >= 0;
const metricText = (value: number | null | undefined) => validMetric(value) ? String(value) : "—";
const colorStyle = (key: string) => ({ "--young-color": `var(--young-${key})` }) as CSSProperties;
export const canShowYoung = (session: SessionPayload) => session.principal.auth_mode === "cas" && session.principal.authenticated && (!!session.jw_session || session.session_version === 2);

function SectionStatus({ section, stale }: { section: YoungSectionState; stale?: boolean }) {
  const time = section.fetched_at ? new Date(section.fetched_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }) : null;
  return <small className="young-section-status">{stale || section.status !== "ok" || !section.complete ? (time ? "上次成功数据 · 待更新" : "暂不可用") : "已更新"}{time ? ` · ${time}` : ""}</small>;
}

/** Equal angles; the visible annular sector AREA, not its radius, encodes hours. */
function sectorPath(index: number, hours: number, max: number) {
  const inner = 33;
  const outer = Math.sqrt(inner ** 2 + (103 ** 2 - inner ** 2) * hours / max);
  const start = (-126 + index * 72 + 1) * Math.PI / 180;
  const end = (-54 + index * 72 - 1) * Math.PI / 180;
  const point = (radius: number, angle: number) => `${180 + radius * Math.cos(angle)},${157 + radius * Math.sin(angle)}`;
  return `M ${point(inner, start)} L ${point(outer, start)} A ${outer},${outer} 0 0 1 ${point(outer, end)} L ${point(inner, end)} A ${inner},${inner} 0 0 0 ${point(inner, start)} Z`;
}

function GrowthCharts({ profile }: { profile: YoungOverview["profile"] }) {
  const modules = DIMENSIONS.map((dimension) => ({ ...dimension, ...profile.modules.find((item) => item.key === dimension.key) }));
  const maxHours = Math.max(1, ...modules.map((item) => validMetric(item.hours) ? item.hours : 0));
  const maxScore = Math.max(0, ...modules.map((item) => validMetric(item.score) ? item.score : 0));
  // A readable display scale, not a grade limit. Grow it for any larger real score.
  const scoreStep = Math.max(0.1, Math.ceil(maxScore / 5 * 10) / 10);
  const scoreCeiling = scoreStep * 5;
  return <>
    <div className="young-total">{validMetric(profile.total_hours) ? <><strong>{profile.total_hours}</strong><span>学时</span></> : <span>学时待确认</span>}</div>
    <svg className="young-rose" viewBox="0 0 360 318" role="img" aria-label={`五育学时分布，${modules.map((item) => `${item.name}：${validMetric(item.hours) ? `${item.hours} 学时` : "待确认"}`).join("，")}`}>
      {[57, 80, 103].map((r) => <circle key={r} cx="180" cy="157" r={r} className="young-rose-guide" />)}
      {modules.map((item, index) => <g key={item.key} style={colorStyle(item.key)}>
        {validMetric(item.hours) && item.hours > 0 && <path d={sectorPath(index, item.hours, maxHours)} fill="var(--young-color)" />}
        <text x={item.x} y={item.y} textAnchor={item.anchor} className="young-rose-label"><tspan className="young-rose-dot">● </tspan>{item.name}</text>
        <text x={item.x} y={item.y + 20} textAnchor={item.anchor} className="young-rose-value">{metricText(item.hours)}<tspan className="young-rose-unit"> 学时</tspan></text>
      </g>)}
      <text x="180" y="153" textAnchor="middle" className="young-rose-center"><tspan x="180">学时</tspan><tspan x="180" dy="19">分布</tspan></text>
    </svg>
    <section className="young-scores" aria-label="五育评分">
      <h2>五育评分</h2>
      <div className="young-score-list">{modules.map((item) => <div key={item.key} className="young-score-row" style={colorStyle(item.key)} aria-label={`${item.name}：${validMetric(item.score) ? `评分 ${item.score}` : "评分待确认"}`}>
        <span>{item.name}</span><span className="young-score-track" aria-hidden="true">{validMetric(item.score) && <span style={{ width: `${item.score / scoreCeiling * 100}%` }} />}</span><span className="young-score-number">{validMetric(item.score) ? item.score.toFixed(2) : "—"}</span>
      </div>)}</div>
      <div className="young-score-axis" aria-hidden="true">{Array.from({ length: 6 }, (_, index) => <span key={index}>{(index * scoreStep).toFixed(1)}</span>)}</div>
    </section>
  </>;
}

export function YoungCard({ session }: { session: SessionPayload }) {
  const active = useWorkspaceActive();
  const { state, refresh } = usePersonalData();
  const eligible = canShowYoung(session);
  useEffect(() => {
    if (active && eligible && state.studentId === session.principal.id && state.youngRefreshAllowed) void refresh(false, ["young"]);
  }, [active, eligible, state.studentId, state.youngRefreshAllowed, session.principal.id, refresh]);
  if (!eligible) return null;
  const entry = state.studentId === session.principal.id ? state.resources.young : undefined;
  const data = entry?.data;
  const loading = entry?.loading || state.opening;
  return <section className="young-overview" aria-label="个人概览">
    <header className="young-heading"><h1>个人概览</h1><button className="icon-button" type="button" aria-label="刷新青春科大" disabled={loading || state.studentId !== session.principal.id || !state.youngRefreshAllowed} onClick={() => void refresh(true, ["young"])}><RefreshCw size={23} aria-hidden="true" /></button></header>
    <div className="young-update" role="status">{loading ? "正在更新…" : entry?.error}</div>
    {!data ? <p className="personal-notice">{loading ? "正在读取本人数据…" : entry?.error ?? "尚未获取本人数据。"}</p> : <>
      <div className="young-meta"><span>青春科大</span><SectionStatus stale={entry?.stale} section={data.sections.profile} /></div>
      <GrowthCharts profile={data.profile} />
      <section className="young-interests" aria-label="我的兴趣标签"><h2>我的兴趣</h2>{(entry?.stale || data.sections.labels.status !== "ok" || !data.sections.labels.complete) && <SectionStatus stale={entry?.stale} section={data.sections.labels} />}
        <div className="young-interest-tags">{data.labels.map((label) => <span key={label.id}>{label.name}</span>)}</div>
        {!data.labels.length && <p className="personal-notice">{data.sections.labels.status === "ok" && data.sections.labels.complete ? "暂未选择兴趣标签。" : "兴趣标签暂不可用。"}</p>}
      </section>
    </>}
  </section>;
}

/** Existing supplementary data stays available below the public activity categories. */
export function YoungActivityNotes({ session }: { session: SessionPayload }) {
  const { state } = usePersonalData();
  const entry = state.studentId === session.principal.id ? state.resources.young : undefined;
  const data = entry?.data;
  if (!canShowYoung(session) || !data) return null;
  return <div className="young-activity-notes">
    <details><summary>我的待参与活动{data.pending_activities.length ? ` · ${data.pending_activities.length}` : ""}</summary>
      <SectionStatus stale={entry?.stale} section={data.sections.pending_activities} />
      <ul className="young-pending">{data.pending_activities.map((activity) => <li key={activity.id}><strong>{activity.name}</strong><small>{activity.start_time || "时间待确认"}</small></li>)}</ul>
      {!data.pending_activities.length && <p className="personal-notice">{data.sections.pending_activities.status === "ok" && data.sections.pending_activities.complete ? "暂无待参与活动。" : "待参与活动暂不可用。"}</p>}
      <small className="young-section-status">仅包含待参与活动，不是全部报名历史。</small>
    </details>
    {!!data.limitations.length && <details><summary>数据说明</summary>{data.limitations.map((line, index) => <p key={index}>{line}</p>)}</details>}
  </div>;
}
