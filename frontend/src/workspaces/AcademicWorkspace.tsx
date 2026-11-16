import { RetainedTabContent, useTabScroll, useWorkspaceActive } from "./WorkspaceActivity";
import { Select } from "../ui/Select";
import type { EventClickArg, EventContentArg, EventInput } from "@fullcalendar/core";
import FullCalendar from "@fullcalendar/react";
import timeGridPlugin from "@fullcalendar/timegrid";
import * as Dialog from "@radix-ui/react-dialog";
import * as Tabs from "@radix-ui/react-tabs";
import {
  AlertTriangle,
  BookOpenCheck,
  CalendarDays,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock3,
  GraduationCap,
  ListChecks,
  MapPin,
  TrendingUp,
  UserRound,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { AskXiaowoButton, Limitations, SourceBadge, WorkspaceEmpty, WorkspaceError, WorkspaceLoading } from "../components/WorkspacePrimitives";
import { usePersonalData, PersonalSyncStatus } from "../data/PersonalDataProvider";
import { apiGet } from "../lib/api";
import { workspaceTransition } from "../lib/workspaceTransition";
import { useGradePetReaction } from "../mascot/useGradePetReaction";
import "./academic.css";
import type {
  AcademicCourses,
  AcademicCourse,
  AcademicMeeting,
  AcademicOverview,
  AcademicProgram,
  AcademicSchedule,
  GradeRecord,
  ProgramCourse,
  SessionPayload,
} from "../types";

interface AcademicWorkspaceProps {
  session: SessionPayload;
  onAsk: (question: string) => void;
}

type AcademicData = {
  overview?: AcademicOverview;
  program?: AcademicProgram;
  courses?: AcademicCourses;
  schedule?: AcademicSchedule;
};

type AcademicErrors = Partial<Record<keyof AcademicData, string>>;

function useAcademicPhone() {
  const [phone, setPhone] = useState(() => typeof window !== "undefined" && window.innerWidth <= 639);
  useEffect(() => {
    const update = () => setPhone(window.innerWidth <= 639);
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);
  return phone;
}

function valueOrDash(value: unknown): string {
  return value === null || value === undefined || value === "" ? "--" : String(value);
}

// Calendar-year semesters use spring/summer/autumn; grade-year suggestions use autumn/spring/summer.
function semesterSortKey(semester: string): [number, number] | null {
  const match = /^(\d{4})年(春|夏|秋)季学期$/.exec((semester || "").trim());
  if (!match) return null;
  return [parseInt(match[1], 10), match[2] === "春" ? 0 : match[2] === "夏" ? 1 : 2];
}

function termSortKey(term: string): [number, number] | null {
  const match = /^(\d+)([春秋夏])$/.exec((term || "").trim());
  if (!match) return null;
  const season = match[2] === "秋" ? 0 : match[2] === "春" ? 1 : 2;
  return [parseInt(match[1], 10), season];
}

const TERM_GRADE_NAMES = ["大一", "大二", "大三", "大四", "大五", "大六"];

function termLabel(term: string): string {
  const key = termSortKey(term);
  if (key) {
    const grade = TERM_GRADE_NAMES[key[0] - 1] ?? `${key[0]}年级`;
    const season = key[1] === 0 ? "秋季" : key[1] === 1 ? "春季" : "夏季";
    return `${grade}·${season}（${term}）`;
  }
  return term || "未标注";
}

function sortGroups<T>(entries: [string, T[]][], keyFn: (s: string) => [number, number] | null): [string, T[]][] {
  return entries.sort((a, b) => {
    const ka = keyFn(a[0]);
    const kb = keyFn(b[0]);
    if (ka && kb) return ka[0] - kb[0] || ka[1] - kb[1];
    if (ka) return -1;
    if (kb) return 1;
    return a[0].localeCompare(b[0], "zh-Hans-CN");
  });
}

function GradeTable({ rows, phone = false }: { rows: AcademicCourses["grades"]; phone?: boolean }) {
  const [selectedSemester, setSelectedSemester] = useState<string | null>(null);
  const groups = new Map<string, GradeRecord[]>();
  for (const row of rows) {
    const key = row.semester || "未标注学期";
    groups.set(key, [...(groups.get(key) ?? []), row]);
  }
  const ordered = sortGroups([...groups.entries()], semesterSortKey);
  const latestSemester = ordered.filter(([semester]) => semesterSortKey(semester)).at(-1)?.[0] ?? ordered.at(-1)?.[0];
  const semester = selectedSemester === "all" || groups.has(selectedSemester ?? "") ? selectedSemester : latestSemester;
  const visible = semester === "all" ? ordered : ordered.filter(([name]) => name === semester);
  if (!rows.length) return <WorkspaceEmpty title="暂无成绩记录" detail="当前数据源没有返回可展示的成绩。" />;
  return (
    <div className="grade-by-semester">
      <label className="academic-semester-select">成绩学期<Select aria-label="成绩学期" value={semester ?? "all"} onValueChange={(selectedValue) => setSelectedSemester(selectedValue)}>
        {[...ordered].reverse().map(([name]) => <option key={name} value={name}>{name}</option>)}
        <option value="all">全部学期</option>
      </Select></label>
      {visible.map(([semester, list]) => (
        <section className="semester-group" key={semester}>
          {(!phone || visible.length > 1) && <div className="semester-heading">
            <h3>{semester}</h3>
            <em>{list.length} 门</em>
          </div>}
          {phone ? <div className="academic-grade-list">{list.map((row, index) => (
            <details className="academic-grade-record" key={`${row.course_name}-${index}`}>
              <summary><span><strong>{valueOrDash(row.course_name)}</strong><small>{valueOrDash(row.credits)} 学分</small></span><b className="academic-grade-score">{row.can_see === false ? "请先完成评教" : valueOrDash(row.score_display ?? row.score)}</b><ChevronDown size={16} aria-hidden="true" /></summary>
              <dl className="academic-grade-detail">
                <div><dt>学分</dt><dd>{valueOrDash(row.credits)}</dd></div>
                <div><dt>绩点</dt><dd>{row.can_see === false ? "--" : valueOrDash(row.grade_point)}</dd></div>
                {row.course_code && <div><dt>课程编号</dt><dd>{row.course_code}</dd></div>}
                {row.lesson_code && <div><dt>教学班</dt><dd>{row.lesson_code}</dd></div>}
              </dl>
            </details>
          ))}</div> : <div className="data-table-wrap">
            <table className="data-table academic-grade-table" aria-label={`${semester}成绩`}>
              <thead><tr><th scope="col">课程</th><th scope="col">学分</th><th scope="col">成绩</th><th scope="col">绩点</th></tr></thead>
              <tbody>{list.map((row, index) => (
                <tr key={`${row.course_name}-${row.semester}-${index}`}>
                  <td className="academic-grade-name"><strong>{valueOrDash(row.course_name)}</strong></td>
                  <td data-label="学分">{valueOrDash(row.credits)}</td>
                  <td data-label="成绩">{row.can_see === false ? "请先完成评教" : valueOrDash(row.score_display ?? row.score)}</td>
                  <td data-label="绩点">{row.can_see === false ? "--" : valueOrDash(row.grade_point)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>}
        </section>
      ))}
    </div>
  );
}

function OverviewView({ data, onAsk, phone }: { data: AcademicOverview; onAsk: (question: string) => void; phone: boolean }) {
  const metrics = [
    { label: "教务 GPA", value: valueOrDash(data.metrics.gpa), detail: `${data.metrics.grade_count} 条成绩记录 · 教务汇总` },
    { label: "已获学分", value: valueOrDash(data.metrics.completed_credits), detail: "教务已通过学分" },
    { label: "本学期学分", value: valueOrDash(data.metrics.current_credits), detail: "按当前课表统计" },
    { label: "加权平均分", value: valueOrDash(data.metrics.weighted_score), detail: "教务汇总" },
    { label: "算术平均分", value: valueOrDash(data.metrics.arithmetic_score), detail: "教务汇总" },
    { label: "不及格学分", value: valueOrDash(data.metrics.failed_credits), detail: "教务汇总" },
  ];
  return (
    <div className="academic-section">
      <div className="academic-metrics" role="region" aria-label="学业摘要">
        {metrics.slice(0, 2).map((metric, index) => <section className={`academic-metric${index === 0 ? " academic-metric--gpa" : ""}`} key={metric.label} aria-label={metric.label}><span>{metric.label}{index === 0 && <span className="academic-metric__tag">GPA</span>}</span><strong>{metric.value}</strong><small>{metric.detail}</small></section>)}
      </div>
      <details className="academic-disclosure academic-more-metrics"><summary>更多成绩统计<ChevronDown size={16} aria-hidden="true" /></summary><div className="academic-extra-metrics">{metrics.slice(2).map((metric) => <section key={metric.label} aria-label={metric.label}><span>{metric.label}</span><strong>{metric.value}</strong><small>{metric.detail}</small></section>)}</div></details>
      <section className="content-section">
        <div className="section-heading"><h2>全部成绩</h2><AskXiaowoButton question="分析我的近期成绩和学习趋势" onAsk={onAsk} /></div>
        <GradeTable rows={data.grades ?? data.recent_grades} phone={phone} />
      </section>
      <Limitations items={data.limitations} />
    </div>
  );
}

function isNonnegativeNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function ProgressBar({ label, value, max }: { label: string; value: number; max: number }) {
  return <div className="academic-progress-bar" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={value}><span style={{ width: `${Math.min(100, (value / max) * 100)}%` }} /></div>;
}

function ProgramView({ data, onAsk }: { data: AcademicProgram; onAsk: (question: string) => void }) {
  const total = data.program.totalCredits ?? data.program.total_credits;
  const modules = data.program.modules ?? [];
  const courses = data.program.courses ?? [];
  const progress = data.progress;
  const progressConfirmed = progress?.taken_courses_known === true
    && isNonnegativeNumber(progress.percent) && progress.percent <= 100
    && isNonnegativeNumber(progress.credits_taken)
    && isNonnegativeNumber(progress.credits_required) && progress.credits_required > 0;
  const moduleProgress = Array.isArray(progress?.modules_progress) ? progress.modules_progress : [];
  const categories = new Set(modules.map((module) => module.category || "未分类"));
  const groupedCourses = new Map<string, ProgramCourse[]>();
  for (const course of courses) {
    const category = course.category?.split("/")[0].trim() || "未分类";
    categories.add(category);
    groupedCourses.set(category, [...(groupedCourses.get(category) ?? []), course]);
  }
  return (
    <div className="academic-section">
      {data.banner && <div className={`program-banner ${data.source.demo ? "program-banner--demo" : "program-banner--fallback"}`}><GraduationCap size={19} /><strong>{data.banner}</strong></div>}
      <details className="academic-disclosure program-information"><summary><span>方案信息{total != null && <small>要求 {total} 学分</small>}</span><ChevronDown size={16} aria-hidden="true" /></summary><div className="program-title-row">
        <div><h2>{data.program.name || "当前培养方案"}</h2><p>{[data.program.college, data.program.grade, total ? `总学分 ${total}` : ""].filter(Boolean).join("，")}</p></div>
        <SourceBadge source={data.source} />
      </div></details>
      <section className="program-progress-summary" aria-label="必修学分进度">
        <div className="program-progress-summary__heading"><h3>必修学分进度</h3>{progressConfirmed && <strong>{String(progress.percent)}%</strong>}</div>
        {progressConfirmed ? <>
          <ProgressBar label="必修学分完成比例" value={progress.percent as number} max={100} />
          <p>{String(progress.credits_taken)} / {String(progress.credits_required)} 学分</p>
          <small>按当前成绩记录与培养方案匹配，以教务审核为准。</small>
        </> : <p className="program-progress-unknown">完成情况暂不可确认<span>当前数据未提供可确认的已修进度。</span></p>}
      </section>
      <section className="content-section">
        <div className="section-heading"><h2>课程模块</h2><span className="academic-section-note">模块内按建议学期排列</span></div>
        {!categories.size && <WorkspaceEmpty title="暂无方案课程" detail="当前方案没有可展示的模块与课程记录。" />}
        <div className="program-module-list">
        {[...categories].map((category) => {
          const module = modules.find((item) => (item.category || "未分类") === category);
          const completion = moduleProgress.find((item: unknown): item is Record<string, unknown> => typeof item === "object" && item !== null && "category" in item && item.category === category);
          const moduleConfirmed = progress?.taken_courses_known === true && completion
            && isNonnegativeNumber(completion.taken) && Number.isInteger(completion.taken)
            && isNonnegativeNumber(completion.total) && Number.isInteger(completion.total)
            && completion.total > 0 && completion.taken <= completion.total;
          const groups = new Map<string, ProgramCourse[]>();
          for (const course of groupedCourses.get(category) ?? []) {
            const key = course.term || "未标注";
            groups.set(key, [...(groups.get(key) ?? []), course]);
          }
          const ordered = sortGroups([...groups.entries()], termSortKey);
          return <section className="program-module" key={category} aria-label={`${category}模块`}>
            <details className="academic-disclosure"><summary className="program-module__heading"><span><strong>{category}</strong><small>{module ? `要求 ${valueOrDash(module.required_credits)} 学分 · ${valueOrDash(module.course_count)} 门课程` : `${(groupedCourses.get(category) ?? []).length} 门课程`}</small></span><ChevronDown size={17} aria-hidden="true" /></summary>
            {moduleConfirmed && <div className="program-module__progress"><span>已匹配 {String(completion.taken)} / {String(completion.total)} 门必修课程</span><ProgressBar label={`${category}必修课程匹配进度`} value={completion.taken as number} max={completion.total as number} /></div>}
            {!ordered.length && <p className="academic-section-note">当前模块暂无课程明细。</p>}
            {ordered.map(([term, list]) => (
            <div className="term-group" key={term}>
              <div className="term-heading"><strong>{termLabel(term)}</strong><em>{list.length} 门</em></div>
              <div className="data-table-wrap">
                <table className="data-table academic-program-table" aria-label={`${category}${termLabel(term)}课程`}>
                  <thead><tr><th scope="col">课程</th><th scope="col">类别</th><th scope="col">性质</th><th scope="col">学分</th><th scope="col" aria-label="操作" /></tr></thead>
                  <tbody>{list.map((course, index) => (
                    <tr key={`${course.code}-${index}`}>
                      <td className="academic-program-name"><strong>{course.name || "未命名课程"}</strong><small className="cell-subtitle">{course.code || ""}</small></td>
                      <td data-label="类别">{valueOrDash(course.category)}</td><td data-label="性质">{valueOrDash(course.required)}</td><td data-label="学分">{valueOrDash(course.credit)}</td>
                      <td className="academic-program-action"><AskXiaowoButton compact question={`点评课程“${course.name || course.code}”`} onAsk={onAsk} /></td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
          ))}</details></section>;
        })}
        </div>
      </section>
      <Limitations items={data.limitations} />
    </div>
  );
}

function CourseArrangements({ course }: { course: AcademicCourse }) {
  const meetings = mergeCourseMeetings([course]).map(({ meeting }) => meeting);
  const teachers = [...new Set([...(course.teacher || "").split(/[,，、]/), ...meetings.flatMap((meeting) => meeting.teachers ?? [])].map((name) => name.trim()).filter(Boolean))];
  return <div className="academic-course-arrangements">
        {course.course_code && <p className="academic-course-code">课程编号：{course.course_code}</p>}
        <p>{meetings.length ? `${meetings.length} 个上课安排` : "排课待确认"}{teachers.length ? ` · ${teachers.length} 位教师` : " · 教师待确认"}</p>
        <p>授课教师：{teachers.join("、") || "待确认"}</p>
        {meetings.length ? <ul>{meetings.map((meeting) => <li key={meeting.meeting_id}>
          <strong>{meeting.day} {meeting.start_time}–{meeting.end_time}</strong>
          <span>{[meeting.weeks, meeting.period_label, meeting.location].filter(Boolean).join(" · ")}</span>
          {!!meeting.teachers?.length && <span>教师：{meeting.teachers.join("、")}</span>}
        </li>)}</ul> : <p>{[course.time, course.location].filter(Boolean).join(" · ") || "暂无可确认的排课，请刷新或查看教务。"}</p>}
  </div>;
}

function CoursesView({ data, onAsk, phone }: { data: AcademicCourses; onAsk: (question: string) => void; phone: boolean }) {
  const active = useWorkspaceActive();
  return (
    <div className="academic-section">
      <section className="content-section content-section--first">
        <div className="section-heading academic-course-heading"><h2>在修课程</h2><span>{data.courses.length} 门</span></div>
        {data.courses.length ? <div className="academic-current-courses">
          {data.courses.map((course, index) => (
            <article className="academic-course-record" key={`${course.course_code}-${index}`}>
              <Dialog.Root key={String(active)} open={active ? undefined : false}>
                <Dialog.Trigger asChild><button type="button" className="academic-course-trigger" aria-label={`查看${course.course_name || course.course_code || "未命名课程"}的教师与排课`}><strong>{course.course_name || "未命名课程"}</strong><span>{valueOrDash(course.credits)} 学分</span></button></Dialog.Trigger>
                <Dialog.Portal>
                  <Dialog.Overlay className="dialog-overlay course-glass-overlay" />
                  <Dialog.Content className="dialog-content course-glass-dialog">
                    <div className="dialog-heading"><div><Dialog.Title>{course.course_name || "未命名课程"}</Dialog.Title><Dialog.Description>{valueOrDash(course.credits)} 学分 · 教师与排课</Dialog.Description></div><Dialog.Close className="icon-button" aria-label="关闭课程详情"><X size={18} /></Dialog.Close></div>
                    <CourseArrangements course={course} />
                  </Dialog.Content>
                </Dialog.Portal>
              </Dialog.Root>
              <button className="academic-course-review" type="button" aria-label={`点评${course.course_name || course.course_code || "这门课程"}`} onClick={() => onAsk(`点评我正在修的课程“${course.course_name || course.course_code}”`)}>点评</button>
            </article>
          ))}
        </div> : <WorkspaceEmpty title="暂无在修课程" detail="当前课业数据源没有返回本学期课程。" />}
      </section>
      <section className="content-section">
        <details className="academic-disclosure academic-record-module"><summary><span><strong>历史成绩记录</strong><small>{data.grades.length} 条记录</small></span><ChevronDown size={17} aria-hidden="true" /></summary>
          <GradeTable rows={data.grades} phone={phone} />
        </details>
      </section>
      <Limitations items={data.limitations} />
    </div>
  );
}

const weekdayNames = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
const periodBands = [
  ["第一节", "07:50-09:25"],
  ["第二节", "09:45-12:10"],
  ["第三节", "14:00-15:35"],
  ["第四节", "15:55-18:20"],
  ["晚间", "19:30-21:55"],
] as const;

type SelectedMeeting = {
  course: AcademicCourse;
  meeting: AcademicMeeting;
  conflict: boolean;
};

type ScheduleEvent = EventInput & { id: string; start: string; end: string; extendedProps: SelectedMeeting };

function mergeCourseMeetings(courses: AcademicCourse[]): SelectedMeeting[] {
  const merged = new Map<string, SelectedMeeting>();
  courses.forEach((course, courseIndex) => {
    // Course codes alone are not teaching-class identities. Old snapshots may
    // merge duplicate teachers only inside their original course object.
    const identity = course.lesson_id ? `id:${course.lesson_id}` : course.lesson_code ? `code:${course.lesson_code}` : `legacy:${courseIndex}`;
    for (const meeting of course.meetings ?? []) {
      const key = JSON.stringify([identity, meeting.weekday, [...new Set(meeting.week_numbers)].sort((a, b) => a - b), meeting.start_time, meeting.end_time, [...new Set(meeting.periods ?? [])].sort((a, b) => a - b), meeting.location]);
      const teachers = (meeting.teachers?.length ? meeting.teachers : (course.teacher || "").split(/[,，、]/)).map((name) => name.trim()).filter(Boolean);
      const existing = merged.get(key);
      if (existing) existing.meeting.teachers = [...new Set([...(existing.meeting.teachers ?? []), ...teachers])];
      else merged.set(key, { course, meeting: { ...meeting, meeting_id: key, teachers: [...teachers] }, conflict: false });
    }
  });
  return [...merged.values()];
}

function parseLocalDate(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const result = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return Number.isNaN(result.getTime()) ? null : result;
}

function addDays(value: Date, days: number): Date {
  const result = new Date(value);
  result.setDate(result.getDate() + days);
  return result;
}

function localDateKey(value: Date): string {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function shortDate(value: Date): string {
  return `${String(value.getMonth() + 1).padStart(2, "0")}月${String(value.getDate()).padStart(2, "0")}日`;
}

function minutes(value: string): number {
  const [hours, mins] = value.split(":").map(Number);
  return hours * 60 + mins;
}

function renderCalendarEvent(info: EventContentArg) {
  const details = info.event.extendedProps as SelectedMeeting;
  const { course, meeting, conflict } = details;
  return (
    <div className="schedule-event-card" data-conflict={conflict || undefined}>
      <div className="schedule-event-card__time">
        <span>{meeting.start_time}</span>
        {conflict && <AlertTriangle size={13} aria-label="与同时间课程重叠" />}
      </div>
      <strong>{course.course_name || "未命名课程"}</strong>
      <span>{meeting.period_label || `${meeting.start_time}-${meeting.end_time}`}</span>
      <span>{meeting.location || "教室待确认"}</span>
      <time>{meeting.end_time}</time>
    </div>
  );
}

function positionDayEvents(events: ScheduleEvent[]) {
  const positions: { event: ScheduleEvent; lane: number; laneCount: number }[] = [];
  let group: typeof positions = [];
  let laneEnds: number[] = [];
  let groupEnd = -1;
  const finishGroup = () => {
    positions.push(...group.map((item) => ({ ...item, laneCount: laneEnds.length })));
    group = [];
    laneEnds = [];
  };
  for (const event of [...events].sort((a, b) => a.start.localeCompare(b.start) || b.end.localeCompare(a.end))) {
    const start = minutes(event.extendedProps.meeting.start_time);
    const end = minutes(event.extendedProps.meeting.end_time);
    if (group.length && start >= groupEnd) finishGroup();
    let lane = laneEnds.findIndex((until) => until <= start);
    if (lane < 0) lane = laneEnds.length;
    laneEnds[lane] = end;
    groupEnd = Math.max(group.length ? groupEnd : -1, end);
    group.push({ event, lane, laneCount: 1 });
  }
  finishGroup();
  return positions;
}

function PhoneSchedule({ dates, events, unknownCount, onSelect }: {
  dates: Date[];
  events: ScheduleEvent[];
  unknownCount: number;
  onSelect: (meeting: SelectedMeeting) => void;
}) {
  const active = useWorkspaceActive();
  const [now, setNow] = useState(() => new Date());
  const [mode, setMode] = useState<"day" | "week">("week");
  const todayIndex = dates.findIndex((date) => localDateKey(date) === localDateKey(now));
  const [selectedDay, setSelectedDay] = useState(() => Math.max(0, todayIndex));
  const weekKey = localDateKey(dates[0]);
  useEffect(() => {
    if (!active) return;
    setNow(new Date());
    const timer = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, [active]);
  useEffect(() => {
    if (todayIndex >= 0) setSelectedDay(todayIndex);
  }, [weekKey, todayIndex]);
  const date = dates[selectedDay];
  const dateKey = localDateKey(date);
  const today = dateKey === localDateKey(now);
  const forDate = (day: Date) => events.filter((event) => event.start.startsWith(localDateKey(day))).sort((a, b) => a.start.localeCompare(b.start));
  const dayEvents = forDate(date);
  const next = today ? dayEvents.find((event) => new Date(event.end).getTime() > now.getTime()) : dayEvents[0];
  const nextLabel = today && next ? (new Date(next.start) <= now ? "正在上课" : "下一节课") : "当天第一节课";
  const weekEvents = dates.flatMap(forDate);
  const timedEvents = weekEvents.filter(({ extendedProps: { meeting } }) => {
    const start = minutes(meeting.start_time), end = minutes(meeting.end_time);
    const clock = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
    return clock.test(meeting.start_time) && (clock.test(meeting.end_time) || meeting.end_time === "24:00")
      && Number.isFinite(start) && Number.isFinite(end) && end > start;
  });
  const axisStart = Math.min(450, ...timedEvents.map(({ extendedProps: { meeting } }) => minutes(meeting.start_time)));
  const axisEnd = Math.max(1335, ...timedEvents.map(({ extendedProps: { meeting } }) => minutes(meeting.end_time)));
  const axisDuration = axisEnd - axisStart;
  const axisTicks = [axisStart];
  for (let time = Math.ceil((axisStart + 1) / 60) * 60; time < axisEnd; time += 60) {
    // Endpoint labels need at least 30 minutes of space at the compact scale.
    if (time - axisStart >= 30 && axisEnd - time >= 30) axisTicks.push(time);
  }
  axisTicks.push(axisEnd);
  const percentAt = (time: number) => `${(time - axisStart) / axisDuration * 100}%`;
  const timeLabel = (time: number) => `${String(Math.floor(time / 60)).padStart(2, "0")}:${String(time % 60).padStart(2, "0")}`;
  const unpositionedCount = weekEvents.length - timedEvents.length;
  const pendingCount = unknownCount + unpositionedCount;
  const dateButtons = dates.map((day, index) => {
    const count = forDate(day).length;
    return <button type="button" key={localDateKey(day)} aria-pressed={selectedDay === index} aria-label={`${shortDate(day)} ${weekdayNames[day.getDay()]}，${count} 节可确认课程`} onClick={() => { setSelectedDay(index); setMode("day"); }}>
      <span>{weekdayNames[day.getDay()].slice(1)}</span><strong>{day.getDate()}</strong><i data-has-events={count > 0 || undefined} aria-hidden="true" />
    </button>;
  });
  return <div className="phone-schedule">
    <div className="phone-schedule-heading"><span>{mode === "week" ? "整周课表 · 点击课程看详情" : `${today ? "今天" : shortDate(date)} · ${weekdayNames[date.getDay()]}`}</span><div className="schedule-view-switch" role="group" aria-label="课表显示方式">
      <button type="button" aria-label="日视图" aria-pressed={mode === "day"} onClick={() => setMode("day")}>日</button>
      <button type="button" aria-label="周视图" aria-pressed={mode === "week"} onClick={() => setMode("week")}>周</button>
    </div></div>
    {mode === "day" && <div className="schedule-date-strip" role="group" aria-label="选择课表日期">{dateButtons}</div>}
    {mode === "day" ? <section className="phone-day-agenda" aria-label="当天课程">
      {next && <button type="button" className="schedule-next-course" onClick={() => onSelect(next.extendedProps)}>
        <span className="schedule-next-course__label"><Clock3 size={16} />{nextLabel}<ChevronRight size={16} /></span>
        <strong>{next.title}</strong><span>{next.extendedProps.meeting.start_time}–{next.extendedProps.meeting.end_time} · {next.extendedProps.meeting.location || "教室待确认"}</span>
      </button>}
      <div className="phone-agenda-heading"><h3>{today ? "今日课程" : "当天课程"}</h3><span>{dayEvents.length} 节已确认</span></div>
      {dayEvents.length ? <ol className="schedule-timeline">{dayEvents.map((event) => {
        const { meeting, conflict } = event.extendedProps;
        const finished = today && new Date(event.end) <= now;
        return <li key={event.id} data-finished={finished || undefined}>
          <div className="schedule-timeline__time"><strong>{meeting.start_time}</strong><span>{meeting.end_time}</span></div>
          <button type="button" className="schedule-timeline__course" onClick={() => onSelect(event.extendedProps)}>
            <strong>{event.title}</strong><span><MapPin size={14} />{meeting.location || "教室待确认"}</span>
            <small>{meeting.period_label || `${meeting.start_time}–${meeting.end_time}`}{finished ? " · 已结束" : ""}</small>
            {conflict && <small className="schedule-mobile-conflict"><AlertTriangle size={13} aria-label="与同时间课程重叠" />时间重叠，请核对</small>}
          </button>
        </li>;
      })}</ol> : <div className="phone-schedule-empty" role="status"><CalendarDays size={25} /><strong>当天暂无可确认课程</strong><p>{unknownCount ? `仍有 ${unknownCount} 门课程排课待确认，请查看下方说明。` : "当前课表没有返回这一天的上课安排。"}</p></div>}
    </section> : <section className="phone-week-overview" aria-label="整周课程概览">
      <div className="phone-week-grid">
        <div className="phone-week-dates schedule-date-strip" role="group" aria-label="选择课表日期"><span className="phone-week-month" aria-hidden="true">{dates[0].getMonth() + 1}月</span>{dateButtons}</div>
        <div className="phone-week-body" style={{ height: `${axisDuration * 0.64}px` }}>
          <div className="phone-week-axis" aria-label="课表时间轴">{axisTicks.map((time) => <time key={time} style={{ top: percentAt(time) }}>{timeLabel(time)}</time>)}</div>
          {dates.map((day) => <div className="phone-week-column" key={localDateKey(day)} data-date={localDateKey(day)} data-today={localDateKey(day) === localDateKey(now) || undefined}>
            {axisTicks.map((time) => <i className="phone-week-gridline" key={time} style={{ top: percentAt(time) }} aria-hidden="true" />)}
            {positionDayEvents(timedEvents.filter((event) => event.start.startsWith(localDateKey(day)))).map(({ event, lane, laneCount }) => {
              const { meeting } = event.extendedProps;
              const conflict = event.extendedProps.conflict || laneCount > 1;
              return <button type="button" className="phone-week-course" key={event.id}
                data-conflict={conflict || undefined} data-short={minutes(meeting.end_time) - minutes(meeting.start_time) < 70 || undefined}
                aria-label={`${event.title}，${meeting.start_time}–${meeting.end_time}，${meeting.location || "教室待确认"}${conflict ? "，与同时间课程重叠" : ""}`}
                style={{ top: percentAt(minutes(meeting.start_time)), height: `${(minutes(meeting.end_time) - minutes(meeting.start_time)) / axisDuration * 100}%`, left: `${lane / laneCount * 100}%`, width: `${100 / laneCount}%` }}
                onClick={() => onSelect({ ...event.extendedProps, conflict })}>
                <time>{meeting.start_time}</time><strong>{event.title}</strong><span>{meeting.location || "教室待确认"}</span>
                {conflict && <span className="phone-week-conflict" aria-hidden="true">重叠</span>}
              </button>;
            })}
          </div>)}
        </div>
      </div>
      {!timedEvents.length && <p className="academic-section-note" role="status">本周暂无可确认课程。{pendingCount > 0 && `仍有 ${pendingCount} 门课程排课待确认。`}</p>}
      {unpositionedCount > 0 && <p className="academic-section-note" role="status">{unpositionedCount} 门课程起止时间待确认，未放入时间轴；切换日视图可核对原始排课。</p>}
      {timedEvents.length > 0 && unknownCount > 0 && <p className="academic-section-note">另有 {unknownCount} 门课程排课待确认，请查看下方说明。</p>}
    </section>}
  </div>;
}

function ScheduleView({ data, onAsk, phone }: { data: AcademicSchedule; onAsk: (question: string) => void; phone: boolean }) {
  const active = useWorkspaceActive();
  const firstDay = Number.isInteger(data.week_start_day) && data.week_start_day! >= 0 && data.week_start_day! <= 6 ? data.week_start_day! : 1;
  const semesterStart = useMemo(() => parseLocalDate(data.semester_start) ?? new Date(), [data.semester_start]);
  const totalWeeks = Math.max(1, data.total_weeks || 1);
  const initialWeek = Math.min(totalWeeks, Math.max(1, data.current_week ?? 1));
  const [selectedWeek, setSelectedWeek] = useState(initialWeek);
  const [selectedMeeting, setSelectedMeeting] = useState<SelectedMeeting | null>(null);
  useEffect(() => { if (!active) setSelectedMeeting(null); }, [active]);

  useEffect(() => {
    setSelectedWeek(Math.min(totalWeeks, Math.max(1, data.current_week ?? 1)));
  }, [data.current_week, data.semester_code, totalWeeks]);

  const weekStart = useMemo(
    () => addDays(semesterStart, (selectedWeek - 1) * 7),
    [selectedWeek, semesterStart],
  );
  const weekEnd = useMemo(() => addDays(weekStart, 6), [weekStart]);
  const dates = useMemo(() => Array.from({ length: 7 }, (_, index) => addDays(weekStart, index)), [weekStart]);
  const events = useMemo<ScheduleEvent[]>(() => {
    const candidates = mergeCourseMeetings(data.courses).filter(({ meeting }) => {
      if (!meeting.week_numbers.includes(selectedWeek)) return false;
      const official = data.week_dates?.[String(selectedWeek)]?.[String(meeting.weekday)];
      const date = (official && parseLocalDate(official)) || addDays(weekStart, (meeting.weekday % 7 - firstDay + 7) % 7);
      return date >= semesterStart && (!data.semester_end || localDateKey(date) <= data.semester_end);
    });
    for (let left = 0; left < candidates.length; left += 1) {
      for (let right = left + 1; right < candidates.length; right += 1) {
        const a = candidates[left].meeting;
        const b = candidates[right].meeting;
        if (
          a.weekday === b.weekday
          && minutes(a.start_time) < minutes(b.end_time)
          && minutes(b.start_time) < minutes(a.end_time)
        ) {
          candidates[left].conflict = true;
          candidates[right].conflict = true;
        }
      }
    }
    return candidates.map((details) => {
      const official = data.week_dates?.[String(selectedWeek)]?.[String(details.meeting.weekday)];
      const meetingDate = (official && parseLocalDate(official)) || addDays(weekStart, (details.meeting.weekday % 7 - firstDay + 7) % 7);
      const dateKey = localDateKey(meetingDate);
      return {
        id: `${details.meeting.meeting_id}-${selectedWeek}`,
        title: details.course.course_name || "未命名课程",
        start: `${dateKey}T${details.meeting.start_time}:00`,
        end: `${dateKey}T${details.meeting.end_time}:00`,
        classNames: [
          "schedule-calendar-event",
          ...(details.conflict ? ["schedule-calendar-event--conflict"] : []),
        ],
        extendedProps: details,
      };
    });
  }, [data.courses, data.semester_end, data.week_dates, firstDay, selectedWeek, semesterStart, weekStart]);

  const onEventClick = useCallback((info: EventClickArg) => {
    setSelectedMeeting(info.event.extendedProps as SelectedMeeting);
  }, []);

  return (
    <div className="academic-section schedule-section">
      <div className="schedule-toolbar">
        <div className="schedule-toolbar__title">
          <span>{data.semester_code || data.semester || "当前学期"}</span>
          <h2>第 {selectedWeek} 周</h2>
          <p>{shortDate(weekStart)} - {shortDate(weekEnd)}</p>
        </div>
        <div className="schedule-toolbar__actions">
          <SourceBadge source={data.source} />
          <div className="schedule-week-controls" aria-label="教学周切换">
            <button
              type="button"
              className="icon-button"
              aria-label="前一周"
              title="前一周"
              disabled={selectedWeek <= 1}
              onClick={() => setSelectedWeek((value) => Math.max(1, value - 1))}
            >
              <ChevronLeft size={19} />
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={data.current_week === null}
              onClick={() => data.current_week && setSelectedWeek(data.current_week)}
            >
              本周
            </button>
            <button
              type="button"
              className="icon-button"
              aria-label="后一周"
              title="后一周"
              disabled={selectedWeek >= totalWeeks}
              onClick={() => setSelectedWeek((value) => Math.min(totalWeeks, value + 1))}
            >
              <ChevronRight size={19} />
            </button>
          </div>
        </div>
      </div>

      {phone ? <PhoneSchedule dates={dates} events={events} unknownCount={data.unparsed_courses.length} onSelect={setSelectedMeeting} /> : <>
      <div className="schedule-period-key" aria-label="课时划分">
        {periodBands.map(([label, range]) => (
          <div key={label}><strong>{label}</strong><span>{range}</span></div>
        ))}
      </div>

      {!events.length && (
        <div className="schedule-week-empty" role="status">第 {selectedWeek} 周暂无可确认课程</div>
      )}
      <p className="schedule-swipe-hint" id="schedule-swipe-hint">左右滑动查看整周，点击课程查看详情</p>
      <div className="schedule-calendar-scroll" role="region" tabIndex={0} aria-describedby="schedule-swipe-hint" aria-label={`第${selectedWeek}周课程表`}>
        <div className="schedule-calendar">
          <FullCalendar
            key={localDateKey(weekStart)}
            plugins={[timeGridPlugin]}
            initialView="timeGridWeek"
            initialDate={localDateKey(weekStart)}
            firstDay={firstDay}
            weekends
            allDaySlot={false}
            headerToolbar={false}
            dayHeaderContent={(info) => (
              <span className="schedule-day-heading" data-today={info.isToday || undefined}>
                <strong>{weekdayNames[info.date.getDay()]}</strong>
                <small>{String(info.date.getMonth() + 1).padStart(2, "0")}/{String(info.date.getDate()).padStart(2, "0")}</small>
              </span>
            )}
            slotMinTime="07:30:00"
            slotMaxTime="22:15:00"
            slotDuration="00:15:00"
            slotLabelInterval="01:00:00"
            slotLabelFormat={{ hour: "2-digit", minute: "2-digit", hour12: false }}
            displayEventTime={false}
            nowIndicator={selectedWeek === data.current_week}
            slotEventOverlap={false}
            eventMinHeight={54}
            eventShortHeight={54}
            expandRows
            height="auto"
            events={events}
            eventContent={renderCalendarEvent}
            eventClick={onEventClick}
          />
        </div>
      </div>
      </>}

      {data.unparsed_courses.length > 0 && (
        <section className="schedule-unparsed" aria-labelledby="schedule-unparsed-title">
          <div className="schedule-unparsed__heading">
            <AlertTriangle size={18} />
            <div><h3 id="schedule-unparsed-title">待确认的排课</h3><p>以下课程缺少可验证的星期、周次或起止时间，未放入课表。</p></div>
          </div>
          <div className="schedule-unparsed__list">
            {data.unparsed_courses.map((course, index) => (
              <article key={`${course.course_code}-${index}`}>
                <strong>{course.course_name || course.course_code || "未命名课程"}</strong>
                <span>{course.raw_schedule || "暂无原始排课文本"}</span>
                <small>{course.reason}</small>
              </article>
            ))}
          </div>
        </section>
      )}
      <Limitations items={data.limitations} />

      <Dialog.Root open={active && selectedMeeting !== null} onOpenChange={(open) => { if (!open) setSelectedMeeting(null); }}>
        <Dialog.Portal>
          <Dialog.Overlay className="dialog-overlay" />
          {selectedMeeting && (
            <Dialog.Content className="dialog-content schedule-detail-dialog">
              <div className="dialog-heading">
                <div>
                  <Dialog.Title>{selectedMeeting.course.course_name || "未命名课程"}</Dialog.Title>
                  <Dialog.Description>{selectedMeeting.course.course_code || "课程编号待确认"}</Dialog.Description>
                </div>
                <Dialog.Close className="icon-button" aria-label="关闭"><X size={18} /></Dialog.Close>
              </div>
              {selectedMeeting.conflict && (
                <div className="schedule-conflict-notice" role="alert"><AlertTriangle size={17} />该课程与同一时间的另一门课程重叠，请核对教务课表。</div>
              )}
              <dl className="schedule-detail-list">
                <div><dt><Clock3 size={16} />上课时间</dt><dd>{selectedMeeting.meeting.day} {selectedMeeting.meeting.start_time}-{selectedMeeting.meeting.end_time}<small>{selectedMeeting.meeting.period_label} · {selectedMeeting.meeting.weeks}</small></dd></div>
                <div><dt><MapPin size={16} />上课地点</dt><dd>{selectedMeeting.meeting.location || "待确认"}</dd></div>
                <div><dt><UserRound size={16} />授课教师</dt><dd>{selectedMeeting.meeting.teachers?.join("、") || selectedMeeting.course.teacher || "待确认"}</dd></div>
              </dl>
              <div className="schedule-detail-dialog__footer">
                <SourceBadge source={data.source} />
                <AskXiaowoButton
                  question={`点评课表中的课程“${selectedMeeting.course.course_name || selectedMeeting.course.course_code}”`}
                  onAsk={(question) => {
                    setSelectedMeeting(null);
                    onAsk(question);
                  }}
                />
              </div>
            </Dialog.Content>
          )}
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}

export function AcademicWorkspace({ session, onAsk }: AcademicWorkspaceProps) {
  const active = useWorkspaceActive();
  const visible = useRef(active);
  visible.current = active;
  const phone = useAcademicPhone();
  const [activeTab, setActiveTab] = useState<keyof AcademicData>(() => phone ? "schedule" : "overview");
  const tabTransitionScope = useRef({});
  const pendingTab = useRef<string | null>(null);
  const tabIntent = (value: keyof AcademicData) => {
    const reselect = () => {
      if (value === activeTab) { pendingTab.current = null; workspaceTransition.cancelPending(tabTransitionScope.current); }
    };
    return {
      onPointerDown: (event: PointerEvent<HTMLButtonElement>) => { if (event.button === 0 && !event.ctrlKey) reselect(); },
      onKeyDown: (event: KeyboardEvent<HTMLButtonElement>) => { if (event.key === "Enter" || event.key === " ") reselect(); },
      onFocus: reselect,
      onClick: reselect,
    };
  };
  const tabScroll = useTabScroll(activeTab);
  const [demoData, setData] = useState<AcademicData>({});
  const personal = usePersonalData();
  const cas = session.principal.auth_mode === "cas";
  const entries = personal.state.studentId === session.principal.id ? personal.state.resources : {};
  const data: AcademicData = cas ? Object.fromEntries(Object.entries(entries).filter(([key]) => key !== "young").map(([key, entry]) => [key, entry.data])) : demoData;
  const [demoErrors, setErrors] = useState<AcademicErrors>({});
  const [demoLoading, setLoading] = useState(true);

  const loadDemo = useCallback(async () => {
    setLoading(true);
    const [overview, program, courses, schedule] = await Promise.allSettled([
      apiGet<AcademicOverview>("/academic/overview"),
      apiGet<AcademicProgram>("/academic/program"),
      apiGet<AcademicCourses>("/academic/courses"),
      apiGet<AcademicSchedule>("/academic/schedule"),
    ]);
    const message = (reason: unknown, fallback: string) => reason instanceof Error ? reason.message : fallback;
    setData({
      ...(overview.status === "fulfilled" ? { overview: overview.value } : {}),
      ...(program.status === "fulfilled" ? { program: program.value } : {}),
      ...(courses.status === "fulfilled" ? { courses: courses.value } : {}),
      ...(schedule.status === "fulfilled" ? { schedule: schedule.value } : {}),
    });
    setErrors({
      ...(overview.status === "rejected" ? { overview: message(overview.reason, "无法加载学业总览。") } : {}),
      ...(program.status === "rejected" ? { program: message(program.reason, "无法加载培养方案。") } : {}),
      ...(courses.status === "rejected" ? { courses: message(courses.reason, "无法加载课程记录。") } : {}),
      ...(schedule.status === "rejected" ? { schedule: message(schedule.reason, "无法加载课表。") } : {}),
    });
    setLoading(false);
  }, []);

  useEffect(() => { if (!cas) void loadDemo(); }, [loadDemo, session.principal.id, cas]);
  const load = useCallback(() => cas ? personal.refresh(true, [activeTab]) : loadDemo(), [cas, personal.refresh, activeTab, loadDemo]);
  useEffect(() => {
    if (active && cas && personal.state.studentId === session.principal.id && personal.state.refreshAllowed) void personal.refresh(false, [activeTab]);
  }, [active, cas, session.principal.id, activeTab, personal.refresh, personal.state.studentId, personal.state.refreshAllowed]);
  const errors: AcademicErrors = cas ? Object.fromEntries(Object.entries(entries).map(([key, entry]) => [key, entry.error])) : demoErrors;
  const loading = cas ? !!personal.state.opening || !!entries[activeTab]?.loading : demoLoading;
  const status = (key: keyof AcademicData) => cas && <PersonalSyncStatus entry={entries[key]} onRefresh={() => void personal.refresh(true, [key])} />;
  useGradePetReaction({
    active: active && activeTab === "overview",
    studentId: session.principal.id,
    eligible: Boolean(session.principal.authenticated && cas
      && data.overview && data.overview.source.demo !== true && data.overview.scope !== "demo"
      && data.overview.owner?.student_id === session.principal.id
      && data.overview.identity.id === session.principal.id
      && !entries.overview?.loading && !entries.overview?.error),
    gpa: data.overview?.metrics.gpa,
    gradeCount: data.overview?.metrics.grade_count ?? 0,
  });

  const hasData = Object.values(data).some(Boolean);
  if (!cas && loading && !hasData) return <WorkspaceLoading label="正在读取你的学业档案" />;
  if (!cas && !hasData) return <WorkspaceError message={Object.values(errors)[0] ?? "无法加载学业数据。"} onRetry={() => void load()} />;
  const identity = data.overview?.identity ?? session.principal.profile;
  const unavailable = (key: keyof AcademicData) => cas && (personal.state.opening || entries[key]?.loading)
    ? <WorkspaceLoading label="正在读取当前数据" />
    : <WorkspaceError message={errors[key] ?? (cas && !personal.state.refreshAllowed ? "学校连接尚未恢复，本机暂无这项数据。" : "当前数据暂不可用。")}
        onRetry={() => void (cas ? personal.refresh(true, [key]) : loadDemo())} />;
  return (
    <Tabs.Root className="workspace-tabs academic-workspace" value={activeTab} onValueChange={(value) => {
      if (value === activeTab || (pendingTab.current === value && workspaceTransition.isPending(tabTransitionScope.current))) return;
      pendingTab.current = value;
      void workspaceTransition.run(() => { pendingTab.current = null; setActiveTab(value as keyof AcademicData); }, { current: () => visible.current, scope: tabTransitionScope.current });
    }}>
      <header className="workspace-header">
        <div><h1>我的学业</h1><p>{[identity?.major, identity?.grade].filter(Boolean).join(" · ") || "身份档案待确认"}</p></div>
        {data[activeTab] && <SourceBadge source={data[activeTab]!.source} />}
      </header>
      {cas && personal.state.storageError && <p role="status" className="personal-notice">{personal.state.storageError}</p>}
      <Tabs.List className="tabs-list academic-segments" data-selected={activeTab} aria-label="学业视图">
        <Tabs.Trigger value="schedule" {...tabIntent("schedule")}><CalendarDays size={15} />课表</Tabs.Trigger>
        <Tabs.Trigger value="overview" {...tabIntent("overview")}><TrendingUp size={15} />成绩</Tabs.Trigger>
        <Tabs.Trigger value="program" {...tabIntent("program")}><BookOpenCheck size={15} />培养方案</Tabs.Trigger>
        <Tabs.Trigger value="courses" {...tabIntent("courses")}><ListChecks size={15} />课程</Tabs.Trigger>
      </Tabs.List>
      <div className="tabs-scroll" {...tabScroll}>
        <RetainedTabContent activeValue={activeTab} value="overview">{status("overview")}{data.overview ? <OverviewView data={data.overview} onAsk={onAsk} phone={phone} /> : unavailable("overview")}</RetainedTabContent>
        <RetainedTabContent activeValue={activeTab} value="program">{status("program")}{data.program ? <ProgramView data={data.program} onAsk={onAsk} /> : unavailable("program")}</RetainedTabContent>
        <RetainedTabContent activeValue={activeTab} value="courses">{status("courses")}{data.courses ? <CoursesView data={data.courses} onAsk={onAsk} phone={phone} /> : unavailable("courses")}</RetainedTabContent>
        <RetainedTabContent activeValue={activeTab} value="schedule">{status("schedule")}{data.schedule ? <ScheduleView data={data.schedule} onAsk={onAsk} phone={phone} /> : unavailable("schedule")}</RetainedTabContent>
      </div>
    </Tabs.Root>
  );
}
