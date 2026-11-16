import { useWorkspaceActive } from "../workspaces/WorkspaceActivity";
import { useEffect, useState } from "react";
import { usePersonalData } from "./PersonalDataProvider";
import type { SessionPayload, YoungSectionState } from "../types";
function SectionStatus({ section, stale }: { section: YoungSectionState; stale?: boolean }) {
  const time = section.fetched_at ? new Date(section.fetched_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }) : null;
  return <small className="young-section-status">{stale || section.status !== "ok" || !section.complete ? (time ? "上次成功数据 · 待更新" : "暂不可用") : "已更新"}{time ? ` · ${time}` : ""}</small>;
}
export function YoungCard({ session }: { session: SessionPayload }) {
  const active = useWorkspaceActive();
  const { state, refresh } = usePersonalData();
  const [open, setOpen] = useState(false);
  const eligible = session.principal.auth_mode === "cas" && session.principal.authenticated && (!!session.jw_session || session.session_version === 2);
  useEffect(() => {
    if (active && open && eligible && state.studentId === session.principal.id && state.youngRefreshAllowed) void refresh(false, ["young"]);
  }, [active, open, eligible, state.studentId, state.youngRefreshAllowed, session.principal.id, refresh]);
  if (session.principal.auth_mode !== "cas" || !session.principal.authenticated || (!session.jw_session && session.session_version !== 2)) return null;
  const entry = state.studentId === session.principal.id ? state.resources.young : undefined;
  const data = entry?.data;
  const loading = entry?.loading || state.opening;
  return <details className="young-card" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>青春科大 · 本人概览</summary>
    <div className="young-card-content">
      <div className="personal-sync" role="status"><span>{loading ? "正在更新…" : entry?.error ?? (entry?.stale ? "本机保存的数据 · 待更新" : "来自当前登录账号")}</span><button type="button" aria-label="刷新青春科大" disabled={loading || !state.youngRefreshAllowed} onClick={() => void refresh(true, ["young"])}>刷新</button></div>
      {!data ? <p className="personal-notice">{entry?.loading ? "正在读取本人数据…" : entry?.error ?? "尚未获取本人数据。"}</p> : <>
        <section aria-label="个人成长"><h3>个人成长 <span>{data.profile.total_hours == null ? "学时待确认" : `${data.profile.total_hours} 学时`}</span></h3><SectionStatus stale={entry?.stale} section={data.sections.profile} />
          <div className="young-modules">{data.profile.modules.map((module) => <div key={module.key}><strong>{module.name}</strong><span>{module.hours == null ? "—" : module.hours}<small> 学时</small></span>{module.score != null && <small>评分 {module.score}</small>}</div>)}</div>
        </section>
        <section aria-label="我的兴趣标签"><h3>兴趣标签</h3><SectionStatus stale={entry?.stale} section={data.sections.labels} /><div className="young-labels">{data.labels.map((label) => <span key={label.id}>{label.name}</span>)}</div>{!data.labels.length && <p className="personal-notice">{data.sections.labels.status === "ok" && data.sections.labels.complete ? "暂未选择兴趣标签。" : "兴趣标签暂不可用。"}</p>}</section>
        <section aria-label="我的待参与活动"><h3>待参与活动 <span>{data.pending_activities.length || ""}</span></h3><SectionStatus stale={entry?.stale} section={data.sections.pending_activities} />
          <ul className="young-pending">{data.pending_activities.map((activity) => <li key={activity.id}><strong>{activity.name}</strong><small>{activity.start_time || "时间待确认"}</small></li>)}</ul>
          {!data.pending_activities.length && <p className="personal-notice">{data.sections.pending_activities.status === "ok" && data.sections.pending_activities.complete ? "暂无待参与活动。" : "待参与活动暂不可用。"}</p>}
          <small className="young-section-status">仅包含待参与活动，不是全部报名历史。</small>
        </section>
        {!!data.limitations.length && <details className="personal-notice"><summary>数据说明</summary>{data.limitations.map((line, index) => <p key={index}>{line}</p>)}</details>}
      </>}
    </div>
  </details>;
}
