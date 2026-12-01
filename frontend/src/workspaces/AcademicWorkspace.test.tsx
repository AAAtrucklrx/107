import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { vi } from "vitest";
import { AcademicWorkspace } from "./AcademicWorkspace";
import { workspaceTransition } from "../lib/workspaceTransition";
import type { AcademicCourse, AcademicSchedule, GradeRecord, SessionPayload } from "../types";

const academicFixtures = vi.hoisted(() => ({
  progress: null as Record<string, unknown> | null,
  grades: [] as GradeRecord[],
  gpa: 3.5 as number | null,
  schedule: null as AcademicSchedule | null,
  courses: [] as AcademicCourse[],
}));

beforeEach(() => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 1024 });
  academicFixtures.progress = null;
  academicFixtures.grades = [];
  academicFixtures.gpa = 3.5;
  academicFixtures.schedule = null;
  academicFixtures.courses = [];
});

afterEach(() => { vi.useRealTimers(); workspaceTransition.cancel(); delete (document as Partial<Document>).startViewTransition; });

vi.mock("@fullcalendar/timegrid", () => ({ default: {} }));
vi.mock("@fullcalendar/react", () => ({
  default: ({
    events,
    eventContent,
    eventClick,
    firstDay,
  }: {
    firstDay: number;
    events: Array<{ id: string; start?: string; extendedProps: Record<string, unknown> }>;
    eventContent: (info: { event: { extendedProps: Record<string, unknown> } }) => ReactNode;
    eventClick: (info: { event: { extendedProps: Record<string, unknown> } }) => void;
  }) => (
    <div data-testid="schedule-calendar" data-first-day={firstDay}>
      {events.map((event) => (
        <button
          type="button"
          key={event.id}
          data-start={event.start}
          onClick={() => eventClick({ event: { extendedProps: event.extendedProps } })}
        >
          {eventContent({ event: { extendedProps: event.extendedProps } })}
        </button>
      ))}
    </div>
  ),
}));

vi.mock("../lib/api", () => ({
  apiGet: vi.fn((path: string) => {
    const source = { kind: "demo_fixture", label: "合成演示数据", demo: true, stale: false };
    if (path.endsWith("/overview")) return Promise.resolve({
      identity: { id: "PB25111691", name: "测试", major: "人工智能", grade: "2025级" },
      metrics: { gpa: academicFixtures.gpa, completed_credits: 25, current_credits: 12.5, grade_count: 6, weighted_score: 81.25, arithmetic_score: null, failed_credits: 0 },
      recent_grades: academicFixtures.grades, source, limitations: [],
    });
    if (path.endsWith("/program")) return Promise.resolve({
      program: {
        name: "人工智能专业培养方案（演示）",
        college: "人工智能与数据科学学院",
        grade: "2025级",
        totalCredits: 160,
        modules: [],
        courses: [{ code: "AI2001", name: "人工智能导论", required: "必修", credit: 3, term: "2秋", category: "专业核心" }],
      },
      progress: academicFixtures.progress,
      source,
      banner: "演示数据：合成个人培养方案",
      limitations: [],
    });
    if (path.endsWith("/courses")) return Promise.resolve({ courses: academicFixtures.courses, grades: [], source, limitations: [] });
    if (academicFixtures.schedule) return Promise.resolve(academicFixtures.schedule);
    return Promise.resolve({
      semester: "2026-2027-1",
      semester_code: "2026-2027-1",
      semester_start: "2026-08-31",
      total_weeks: 18,
      current_week: 1,
      courses: [
        {
          course_code: "CS2502A",
          course_name: "数据结构A",
          teacher: "演示教师乙",
          credits: 4,
          semester: "2026-2027-1",
          meetings: [{
            meeting_id: "CS2502A-0-1-07:50",
            weekday: 1,
            day: "周一",
            week_numbers: [1],
            weeks: "1周",
            periods: [1, 2],
            period_label: "第1-2节",
            start_time: "07:50",
            end_time: "09:25",
            location: "3A313",
            raw: "周一 1周 第1-2节",
          }],
        },
        {
          course_code: "CS2003",
          course_name: "系统程序设计基础",
          teacher: "演示教师己",
          credits: 2.5,
          semester: "2026-2027-1",
          meetings: [{
            meeting_id: "CS2003-0-1-08:40",
            weekday: 1,
            day: "周一",
            week_numbers: [1],
            weeks: "1周",
            periods: [2, 3],
            period_label: "第2-3节",
            start_time: "08:40",
            end_time: "10:30",
            location: "3C302",
            raw: "周一 1周 第2-3节",
          }],
        },
      ],
      unparsed_courses: [{
        course_code: "UNPARSED",
        course_name: "待确认课程",
        reason: "排课缺少可确认的星期、周次或起止时间。",
        raw_schedule: "时间待定",
      }],
      source,
      limitations: ["演示课表为合成数据，不用于真实到课判断。"],
    });
  }),
}));

const session: SessionPayload = {
  principal: {
    id: "PB25111691", auth_mode: "demo", authenticated: true,
    profile: { id: "PB25111691", name: "测试", major: "人工智能", grade: "2025级" },
    is_admin: false, review_namespace: null,
  },
  capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false },
  csrf_token: "csrf",
};

test("program keeps identity/source labels and one Xiaowo action per course", async () => {
  const user = userEvent.setup();
  const onAsk = vi.fn();
  render(<AcademicWorkspace session={session} onAsk={onAsk} />);
  await waitFor(() => expect(screen.getByText("我的学业")).toBeInTheDocument());
  expect(screen.getByText("人工智能 · 2025级")).toBeInTheDocument();
  await user.click(screen.getByRole("tab", { name: /培养方案/ }));
  expect(screen.getByText("演示数据：合成个人培养方案")).toBeInTheDocument();
  expect(screen.getByText("人工智能专业培养方案（演示）")).toBeInTheDocument();
  const actions = screen.getAllByRole("button", { name: "问问小蛙助手" });
  expect(actions).toHaveLength(1);
  expect(screen.queryByText("查冲突")).not.toBeInTheDocument();
  expect(screen.queryByText("加日程")).not.toBeInTheDocument();
  await user.click(actions[0]);
  expect(onAsk).toHaveBeenCalledWith("点评课程“人工智能导论”");
});

test("schedule filters by week, marks overlaps, and opens one course action", async () => {
  const user = userEvent.setup();
  const onAsk = vi.fn();
  render(<AcademicWorkspace session={session} onAsk={onAsk} />);
  await waitFor(() => expect(screen.getByText("我的学业")).toBeInTheDocument());
  await user.click(screen.getByRole("tab", { name: /课表/ }));

  expect(screen.getByRole("heading", { name: "第 1 周" })).toBeInTheDocument();
  expect(screen.getByText("08月31日 - 09月06日")).toBeInTheDocument();
  expect(screen.getByLabelText("课时划分")).toHaveTextContent("第一节07:50-09:25");
  expect(screen.getByLabelText("课时划分")).toHaveTextContent("第四节15:55-18:20");
  expect(screen.getAllByLabelText("与同时间课程重叠")).toHaveLength(2);
  expect(screen.getByText("暂无排课时间")).toBeVisible();
  expect(screen.getByText("可能是 MOOC 或实践课，记得按课程要求参加并完成。")).toBeVisible();
  expect(screen.queryByText("查看排课信息")).not.toBeInTheDocument();
  expect(screen.queryByText("时间待定")).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: /数据结构A/ }));
  expect(screen.getByRole("dialog")).toHaveTextContent("周一 07:50-09:25");
  expect(screen.getByRole("dialog")).toHaveTextContent("3A313");
  expect(screen.getByRole("dialog")).toHaveTextContent("演示教师乙");
  const ask = screen.getByRole("button", { name: "问问小蛙助手" });
  await user.click(ask);
  expect(onAsk).toHaveBeenCalledWith("点评课表中的课程“数据结构A”");
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

  await user.click(screen.getByRole("button", { name: "后一周" }));
  expect(screen.getByRole("heading", { name: "第 2 周" })).toBeInTheDocument();
  expect(screen.getByText("第 2 周暂无可确认课程")).toBeInTheDocument();
});

test.each([
  null,
  { taken_courses_known: false, percent: 0, credits_taken: 0, credits_required: 160, modules_progress: [{ category: "专业核心", taken: 0, total: 8 }] },
  { taken_courses_known: true, percent: null, credits_taken: 0, credits_required: 160 },
])("unconfirmed program progress never presents placeholder zero as completion (%j)", async (progress) => {
  academicFixtures.progress = progress;
  const user = userEvent.setup();
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业");
  await user.click(screen.getByRole("tab", { name: /培养方案/ }));

  expect(screen.getByText("完成情况暂不可确认")).toBeInTheDocument();
  expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  expect(screen.queryByText("0%")).not.toBeInTheDocument();
});

test("program progress uses confirmed service values and keeps module completion in courses", async () => {
  academicFixtures.progress = {
    taken_courses_known: true,
    percent: 18.75,
    credits_taken: 3,
    credits_required: 16,
    modules_progress: [{ category: "专业核心", taken: 1, total: 4 }],
  };
  const user = userEvent.setup();
  const onAsk = vi.fn();
  render(<AcademicWorkspace session={session} onAsk={onAsk} />);
  await screen.findByText("我的学业");
  await user.click(screen.getByRole("tab", { name: /培养方案/ }));

  const totalProgress = screen.getByRole("region", { name: "必修学分进度" });
  expect(within(totalProgress).getByText("18.75%")).toBeInTheDocument();
  expect(within(totalProgress).getByText("3 / 16 学分")).toBeInTheDocument();
  expect(within(totalProgress).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "18.75");
  const module = screen.getByRole("region", { name: "专业核心模块" });
  expect(within(module).getByText("已匹配 1 / 4 门必修课程")).toBeInTheDocument();
  expect(within(module).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "1");
  expect(within(module).getByText("人工智能导论")).toBeInTheDocument();
  await user.click(within(module).getByRole("button", { name: "问问小蛙助手" }));
  expect(onAsk).toHaveBeenCalledWith("点评课程“人工智能导论”");
});

test("a confirmed zero is displayed as zero rather than missing progress", async () => {
  academicFixtures.progress = {
    taken_courses_known: true, percent: 0, credits_taken: 0, credits_required: 16,
    modules_progress: [{ category: "专业核心", taken: 0, total: 4 }],
  };
  const user = userEvent.setup();
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业");
  await user.click(screen.getByRole("tab", { name: /培养方案/ }));
  expect(screen.getByText("0%")).toBeInTheDocument();
  expect(screen.getByText("0 / 16 学分")).toBeInTheDocument();
  expect(screen.getByRole("progressbar", { name: "专业核心必修课程匹配进度" })).toHaveAttribute("aria-valuenow", "0");
});

test("grade cards preserve zero scores and missing values without deriving GPA", async () => {
  academicFixtures.gpa = null;
  academicFixtures.grades = [
    { course_name: "未出分课程", semester: "2026年秋季学期", credits: 2 },
    { course_name: "零分记录", semester: "2026年秋季学期", credits: 0, score: 0, grade_point: 0 },
  ];
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业");
  expect(within(screen.getByRole("region", { name: "教务 GPA" })).getByText("--")).toBeInTheDocument();
  const table = screen.getByRole("table", { name: "2026年秋季学期成绩" });
  expect(within(table).getAllByRole("row")).toHaveLength(3);
  expect(within(within(table).getByRole("row", { name: /零分记录/ })).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["零分记录", "0", "0", "0"]);
  expect(within(within(table).getByRole("row", { name: /未出分课程/ })).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["未出分课程", "2", "--", "--"]);
});

const labSchedule = (): AcademicSchedule => ({
  semester: "2026秋", semester_code: "2026秋", semester_start: "2026-08-30", week_start_day: 0,
  total_weeks: 20, current_week: 9, courses: [{ lesson_id: "LAB_A", course_code: "SYNTHETIC_LAB", course_name: "合成数字电路实验", teacher: "合成教师甲、合成教师乙", meetings: [
    { meeting_id: "old-a", weekday: 7, day: "周日", week_numbers: [9, 10], weeks: "9-10周", periods: [6, 7], period_label: "第6-7节", start_time: "14:00", end_time: "15:35", location: "合成实验室", raw: "", teachers: ["合成教师甲"] },
    { meeting_id: "old-b", weekday: 7, day: "周日", week_numbers: [10, 9], weeks: "9-10周", periods: [6, 7], period_label: "第6-7节", start_time: "14:00", end_time: "15:35", location: "合成实验室", raw: "", teachers: ["合成教师乙"] },
  ] }], unparsed_courses: [], source: { kind: "real", label: "合成教务来源" }, limitations: [],
});
test("co-teachers share one lesson event with full teachers only in detail and no self conflict", async () => {
  academicFixtures.schedule = labSchedule(); render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: /课表/ }));
  const calendar = screen.getByTestId("schedule-calendar"); expect(within(calendar).getAllByRole("button")).toHaveLength(1);
  expect(within(calendar).queryByText(/合成教师/)).not.toBeInTheDocument(); expect(screen.queryByLabelText("与同时间课程重叠")).not.toBeInTheDocument();
  await userEvent.click(within(calendar).getByRole("button")); expect(screen.getByRole("dialog")).toHaveTextContent("合成教师甲、合成教师乙");
});
test("school Sunday week boundary and week 20 remain navigable", async () => {
  academicFixtures.schedule = labSchedule(); render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: /课表/ }));
  expect(screen.getByText("10月25日 - 10月31日")).toBeInTheDocument(); const calendar = screen.getByTestId("schedule-calendar");
  expect(calendar).toHaveAttribute("data-first-day", "0"); expect(within(calendar).getAllByRole("button")[0]).toHaveAttribute("data-start", "2026-10-25T14:00:00");
  for (let i = 9; i < 20; i++) await userEvent.click(screen.getByRole("button", { name: "后一周" }));
  expect(screen.getByRole("heading", { name: "第 20 周" })).toBeInTheDocument(); expect(screen.getByRole("button", { name: "后一周" })).toBeDisabled();
});
test("official week date mapping overrides derived dates", async () => {
  const data = labSchedule(); data.week_dates = { "9": { "7": "2026-10-26" } }; academicFixtures.schedule = data;
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: /课表/ }));
  expect(within(screen.getByTestId("schedule-calendar")).getAllByRole("button")[0]).toHaveAttribute("data-start", "2026-10-26T14:00:00");
});
test("different classes and distinct place or exact weeks are not silently merged", async () => {
  const data = labSchedule(); const base = data.courses[0]; data.courses = [base, { ...base, lesson_id: "LAB_B", course_name: "另一教学班", meetings: [base.meetings![0]] }];
  base.meetings!.push({ ...base.meetings![0], meeting_id: "room", location: "另一个实验室" }); base.meetings!.push({ ...base.meetings![0], meeting_id: "weeks", week_numbers: [9] }); academicFixtures.schedule = data;
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: /课表/ }));
  expect(within(screen.getByTestId("schedule-calendar")).getAllByRole("button")).toHaveLength(4); expect(screen.getAllByLabelText("与同时间课程重叠")).toHaveLength(4);
});
test("grade display uses official text, preserves decimal and hides evaluation restricted values", async () => {
  academicFixtures.grades = [
    { course_name: "等级制", semester: "2026年秋季学期", credits: 2, score: 85, score_display: "优秀", grade_point: null },
    { course_name: "小数分", semester: "2026年春季学期", credits: 1, score: 89.5, score_display: "89.5", grade_point: 3.7 },
    { course_name: "待评教", semester: "2026年夏季学期", credits: 1, score: 99, score_display: "99", grade_point: 4.3, can_see: false },
  ]; render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业");
  await userEvent.click(screen.getByRole("button", { name: "成绩学期" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "全部学期" }));
  const tables = screen.getAllByRole("table");
  expect(tables.map(t => t.getAttribute("aria-label"))).toEqual(["2026年春季学期成绩", "2026年夏季学期成绩", "2026年秋季学期成绩"]);
  expect(within(tables[2]).getByRole("row", { name: /等级制/ })).toHaveTextContent("优秀--"); expect(within(tables[0]).getByText("89.5")).toBeInTheDocument();
  expect(within(tables[1]).getByText("请先完成评教")).toBeInTheDocument(); expect(within(tables[1]).queryByText("99")).not.toBeInTheDocument(); expect(within(tables[1]).queryByText("4.3")).not.toBeInTheDocument();
  expect(screen.getByRole("region", { name: "教务 GPA" })).toHaveTextContent("3.5"); expect(screen.getByRole("region", { name: "已获学分" })).toHaveTextContent("25");
  expect(screen.getByRole("region", { name: "加权平均分" })).toHaveTextContent("81.25"); expect(screen.getByRole("region", { name: "算术平均分" })).toHaveTextContent("--"); expect(screen.getByRole("region", { name: "不及格学分" })).toHaveTextContent("0");
});

test("legacy snapshots merge within a course but never merge two class rows with the same course code", async () => {
 const data = labSchedule(); delete data.courses[0].lesson_id; data.courses.push({ ...data.courses[0], meetings: [data.courses[0].meetings![0]] }); academicFixtures.schedule = data;
 render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: /课表/ }));
 expect(within(screen.getByTestId("schedule-calendar")).getAllByRole("button")).toHaveLength(2); expect(screen.getAllByLabelText("与同时间课程重叠")).toHaveLength(2);
});
test("explicit lesson identity allows co-teacher records across course rows to share one event", async () => {
 const data = labSchedule(); data.courses.push({ ...data.courses[0], meetings: [data.courses[0].meetings![0]] }); academicFixtures.schedule = data;
 render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: /课表/ }));
 expect(within(screen.getByTestId("schedule-calendar")).getAllByRole("button")).toHaveLength(1); expect(screen.queryByLabelText("与同时间课程重叠")).not.toBeInTheDocument();
});

test("course list keeps long laboratory arrangements and teachers in collapsed details", async () => {
 const course = labSchedule().courses[0]; course.time = "全部排课长文本"; course.credits = 2; academicFixtures.courses = [course];
 render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: "课程" }));
 await userEvent.click(screen.getByLabelText("查看合成数字电路实验的教师与排课"));
 expect(screen.getByText("1 个上课安排 · 2 位教师")).toBeInTheDocument();
 const details = screen.getByRole("dialog");
 expect(details).toHaveTextContent("合成教师甲、合成教师乙"); expect(details).toHaveTextContent("9-10周"); expect(details).toHaveTextContent("14:00–15:35"); expect(details).toHaveTextContent("合成实验室");
 await userEvent.keyboard("{Escape}");
 expect(screen.getAllByRole("button", { name: "点评合成数字电路实验" })).toHaveLength(1);
});
test("legacy course text stays available in expandable details when meetings are missing", async () => {
 academicFixtures.courses = [{ course_name: "合成旧课", teacher: "合成教师甲,合成教师乙", credits: 2, time: "周一 1-16周 第1-2节", location: "合成教室" }];
 render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: "课程" }));
 await userEvent.click(screen.getByLabelText("查看合成旧课的教师与排课")); const details = screen.getByRole("dialog");
 expect(details).toHaveTextContent("周一 1-16周 第1-2节"); expect(details).toHaveTextContent("合成教室");
});
test("last teaching week stays selectable but has no events after the official semester end", async () => {
 const data = labSchedule(); data.current_week = 20; data.semester_end = "2027-01-15";
 data.courses[0].meetings = [{ ...data.courses[0].meetings![0], weekday: 6, day: "周六", week_numbers: [20] }]; academicFixtures.schedule = data;
 render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: /课表/ }));
 expect(screen.getByRole("heading", { name: "第 20 周" })).toBeInTheDocument(); expect(within(screen.getByTestId("schedule-calendar")).queryAllByRole("button")).toHaveLength(0);
});

test("old meeting teacher fallback does not count the combined teacher string as another person", async () => {
 const course = labSchedule().courses[0]; course.teacher = "合成教师甲,合成教师乙"; for (const meeting of course.meetings!) delete meeting.teachers; academicFixtures.courses = [course];
 render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业"); await userEvent.click(screen.getByRole("tab", { name: "课程" }));
 await userEvent.click(screen.getByLabelText("查看合成数字电路实验的教师与排课"));
 expect(screen.getByText("1 个上课安排 · 2 位教师")).toBeInTheDocument();
});

test("phone defaults to the full seven-day week and keeps day view and weekend details reachable", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-10-29T10:00:00"));
  const data = labSchedule();
  data.courses.push({ course_name: "周四课程", lesson_id: "THU", meetings: [{ ...data.courses[0].meetings![0], weekday: 4, day: "周四" }] });
  academicFixtures.schedule = data;
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业");
  expect(screen.getByRole("tab", { name: "课表" })).toHaveAttribute("data-state", "active");
  const dates = screen.getByRole("group", { name: "选择课表日期" });
  expect(within(dates).getAllByRole("button")).toHaveLength(7);
  expect(within(dates).getByRole("button", { name: /10月29日/ })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: "周视图" })).toHaveAttribute("aria-pressed", "true");
  const week = screen.getByRole("region", { name: "整周课程概览" });
  expect(week).toHaveTextContent("周四课程");
  const axis = week.querySelector(".phone-week-axis")!;
  expect(axis).toHaveTextContent("22:15");
  expect(within(axis as HTMLElement).queryByText("22:00")).not.toBeInTheDocument();
  expect(week).toHaveTextContent("合成数字电路实验");
  expect(week.querySelectorAll(".phone-week-column")).toHaveLength(7);
  await userEvent.click(screen.getByRole("button", { name: "日视图" }));
  expect(screen.getByRole("region", { name: "当天课程" })).toHaveTextContent("周四课程");
  await userEvent.click(screen.getByRole("button", { name: "周视图" }));
  await userEvent.click(within(screen.getByRole("region", { name: "整周课程概览" })).getByRole("button", { name: /合成数字电路实验/ }));
  expect(screen.getByRole("dialog")).toHaveTextContent("合成教师甲、合成教师乙");
});

test("phone week aligns true start times and preserves multi-period lab duration", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 320 });
  const data = labSchedule();
  data.courses.push({ lesson_id: "LONG_LAB", course_name: "周六长实验", meetings: [{ ...data.courses[0].meetings![0], weekday: 6, day: "周六", end_time: "17:35" }] });
  academicFixtures.schedule = data;
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业");
  const week = screen.getByRole("region", { name: "整周课程概览" });
  const sunday = within(week).getByRole("button", { name: /合成数字电路实验/ });
  const saturday = within(week).getByRole("button", { name: /周六长实验/ });
  expect(sunday.style.top).toBe(saturday.style.top);
  expect(parseFloat(sunday.style.top)).toBeCloseTo(44.07, 1);
  expect(parseFloat(sunday.style.height)).toBeCloseTo(10.73, 1);
  expect(parseFloat(saturday.style.height)).toBeCloseTo(24.29, 1);
  expect(saturday).toHaveAccessibleName(/14:00.*17:35/);
  const days = within(screen.getByRole("group", { name: "选择课表日期" })).getAllByRole("button");
  expect(days[0]).toHaveAccessibleName(/周日/);
  expect(days[6]).toHaveAccessibleName(/周六/);
});

test("phone week keeps overlapping classes separately reachable without covering each other", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  const data = labSchedule();
  data.courses.push({ lesson_id: "OVERLAP", course_name: "重叠课程", meetings: [{ ...data.courses[0].meetings![0], start_time: "14:30", end_time: "16:00" }] });
  academicFixtures.schedule = data;
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业");
  const week = screen.getByRole("region", { name: "整周课程概览" });
  const first = within(week).getByRole("button", { name: /合成数字电路实验/ });
  const second = within(week).getByRole("button", { name: /重叠课程/ });
  expect(first.style.left).not.toBe(second.style.left);
  expect(first.style.width).toBe("50%");
  expect(second.style.width).toBe("50%");
  await userEvent.click(second);
  expect(screen.getByRole("dialog")).toHaveTextContent("该课程与同一时间的另一门课程重叠");
});

test("phone week includes real meetings outside the usual time axis", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  const data = labSchedule();
  data.courses[0].meetings = [{ ...data.courses[0].meetings![0], start_time: "06:00", end_time: "07:00" }, { ...data.courses[0].meetings![0], start_time: "22:30", end_time: "23:30" }];
  academicFixtures.schedule = data;
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业");
  const week = screen.getByRole("region", { name: "整周课程概览" });
  const early = within(week).getByRole("button", { name: /06:00.*07:00/ });
  const late = within(week).getByRole("button", { name: /22:30.*23:30/ });
  expect(parseFloat(early.style.top)).toBe(0);
  expect(parseFloat(late.style.top) + parseFloat(late.style.height)).toBeCloseTo(100, 3);
  expect(screen.getByLabelText("课表时间轴")).toHaveTextContent("06:00");
  expect(screen.getByLabelText("课表时间轴")).toHaveTextContent("23:30");
});

test("phone week does not turn malformed clock values into an invented teaching time", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  const data = labSchedule();
  data.courses[0].meetings = [{ ...data.courses[0].meetings![0], start_time: "14:99", end_time: "17:00" }];
  academicFixtures.schedule = data;
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />); await screen.findByText("我的学业");
  const week = screen.getByRole("region", { name: "整周课程概览" });
  expect(within(week).queryByRole("button", { name: /合成数字电路实验/ })).not.toBeInTheDocument();
  expect(week).toHaveTextContent("1 门课程起止时间待确认");
  await userEvent.click(screen.getByRole("button", { name: "日视图" }));
  await userEvent.click(screen.getByRole("button", { name: /10月25日/ }));
  expect(screen.getByRole("region", { name: "当天课程" })).toHaveTextContent("合成数字电路实验");
});

test("phone day view follows official date overrides and never calls uncertain arrangements a free day", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  const data = labSchedule();
  data.week_dates = { "9": { "7": "2026-10-26" } };
  data.unparsed_courses = [{ course_name: "时间未知课程", course_code: "UNK", reason: "尚无排课", raw_schedule: "时间待定" }];
  academicFixtures.schedule = data;
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业");
  await userEvent.click(screen.getByRole("button", { name: /10月26日/ }));
  expect(screen.getByRole("region", { name: "当天课程" })).toHaveTextContent("合成数字电路实验");
  await userEvent.click(screen.getByRole("button", { name: /10月27日/ }));
  expect(screen.getByRole("region", { name: "当天课程" })).toHaveTextContent("当天暂无可确认课程");
  expect(screen.getByRole("region", { name: "当天课程" })).toHaveTextContent("另有 1 门课程暂无排课时间");
  expect(screen.queryByText(/今天没课|今日无课/)).not.toBeInTheDocument();
});

test("phone grades switch semester and reveal official values only in course details", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  academicFixtures.grades = [
    { course_name: "春季课程", semester: "2026年春季学期", score_display: "89.5", credits: 3, grade_point: 3.7 },
    { course_name: "秋季课程", semester: "2026年秋季学期", score_display: "优秀", credits: 2, grade_point: null },
    { course_name: "待评教课程", semester: "2026年秋季学期", score: 99, score_display: "99", credits: 1, grade_point: 4.3, can_see: false },
  ];
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业");
  await userEvent.click(screen.getByRole("tab", { name: "成绩" }));
  expect(screen.getByRole("region", { name: "学业摘要" }).querySelectorAll("section")).toHaveLength(2);
  const stats = screen.getByText("更多成绩统计").closest("details")!;
  expect(stats).not.toHaveAttribute("open");
  const grade = screen.getByText("秋季课程").closest("details")!;
  expect(grade).not.toHaveAttribute("open");
  expect(grade).toHaveTextContent("优秀");
  await userEvent.click(within(grade).getByText("秋季课程"));
  expect(grade).toHaveAttribute("open");
  expect(grade).toHaveTextContent("学分2");
  expect(screen.getByText("请先完成评教")).toBeInTheDocument();
  expect(screen.queryByText("99")).not.toBeInTheDocument();
  expect(screen.queryByText("4.3")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "成绩学期" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "2026年春季学期" }));
  expect(screen.getByText("春季课程")).toBeInTheDocument();
  expect(screen.queryByText("秋季课程")).not.toBeInTheDocument();
});

test("program information and modules start folded while current courses are directly reachable", async () => {
  academicFixtures.courses = [labSchedule().courses[0]];
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业");
  await userEvent.click(screen.getByRole("tab", { name: "培养方案" }));
  expect(screen.getByText("方案信息").closest("details")).not.toHaveAttribute("open");
  const module = screen.getByRole("region", { name: "专业核心模块" }).querySelector("details")!;
  expect(module).not.toHaveAttribute("open");
  await userEvent.click(module.querySelector("summary")!);
  expect(module).toHaveAttribute("open");
  expect(within(module).getByText("人工智能导论")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("tab", { name: "课程" }));
  expect(screen.getByRole("heading", { name: "在修课程" })).toBeInTheDocument();
  const course = screen.getByLabelText("查看合成数字电路实验的教师与排课");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "点评合成数字电路实验" })).toBeInTheDocument();
});

test("compact phone course row keeps only name and credits and reviews through the existing chat action", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  const course = labSchedule().courses[0];
  course.credits = 0;
  academicFixtures.courses = [course];
  const onAsk = vi.fn();
  render(<AcademicWorkspace session={session} onAsk={onAsk} />);
  await screen.findByText("我的学业");
  await userEvent.click(screen.getByRole("tab", { name: "课程" }));
  const summary = screen.getByLabelText("查看合成数字电路实验的教师与排课");
  expect(summary).toHaveTextContent("合成数字电路实验0 学分");
  expect(summary).not.toHaveTextContent(/合成教师|合成实验室|SYNTHETIC_LAB|个上课安排/);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "点评合成数字电路实验" }));
  expect(onAsk).toHaveBeenCalledExactlyOnceWith("点评我正在修的课程“合成数字电路实验”");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await userEvent.click(summary);
  const detail = screen.getByRole("dialog", { name: "合成数字电路实验" });
  expect(detail).toHaveTextContent("授课教师：合成教师甲、合成教师乙");
  expect(detail).toHaveTextContent("课程编号：SYNTHETIC_LAB");
  expect(detail.querySelectorAll("li")).toHaveLength(1);
  expect(detail).toHaveTextContent("9-10周 · 第6-7节 · 合成实验室");
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(summary).toHaveFocus();
});

test("compact phone grades show official score and credits without repetitive instructions or a second semester heading", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  academicFixtures.grades = [{ course_name: "等级制课程", semester: "2026年秋季学期", credits: 0, score: 85, score_display: "优秀", grade_point: null }];
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByText("我的学业");
  await userEvent.click(screen.getByRole("tab", { name: "成绩" }));
  const summary = screen.getByText("等级制课程").closest("summary")!;
  expect(summary).toHaveTextContent("等级制课程0 学分优秀");
  expect(screen.queryByText("点击查看课程详情")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "2026年秋季学期" })).not.toBeInTheDocument();
  expect(screen.queryByText("85")).not.toBeInTheDocument();
  await userEvent.click(summary);
  expect(summary.closest("details")).toHaveTextContent("绩点--");
});

test("switching academic tabs retains the selected week and phone day view", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByRole("heading", { name: "第 1 周" });
  await userEvent.click(screen.getByRole("button", { name: "后一周" }));
  await userEvent.click(screen.getByRole("button", { name: "日视图" }));
  await userEvent.click(screen.getByRole("tab", { name: "成绩" }));
  expect(screen.queryByRole("button", { name: "后一周" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("tab", { name: "课表" }));
  expect(screen.getByRole("heading", { name: "第 2 周" })).toBeVisible();
  expect(screen.getByRole("button", { name: "日视图" })).toHaveAttribute("aria-pressed", "true");
});

function holdTabSnapshots() {
  const updates: Array<() => void> = [];
  const skipped = vi.fn();
  document.startViewTransition = vi.fn((callback: () => void) => {
    updates.push(callback);
    return { ready: new Promise<void>(() => {}), finished: new Promise<void>(() => {}), updateCallbackDone: Promise.resolve(), skipTransition: skipped, types: new Set<string>() };
  }) as typeof document.startViewTransition;
  return { updates, skipped };
}

test.each(["pointer", "keyboard"])("reselecting the current academic tab by %s cancels its delayed destination", async (input) => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  const schedule = await screen.findByRole("tab", { name: "课表" });
  const { updates, skipped } = holdTabSnapshots();
  await userEvent.click(screen.getByRole("tab", { name: "成绩" }));
  expect(updates).toHaveLength(1);
  expect(schedule).toHaveAttribute("aria-selected", "true");
  if (input === "pointer") await userEvent.click(schedule);
  else { await userEvent.keyboard("{ArrowLeft}"); await waitFor(() => expect(schedule).toHaveFocus()); }
  act(() => updates[0]());
  expect(skipped).toHaveBeenCalledTimes(1);
  expect(schedule).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("heading", { name: "第 1 周" })).toBeVisible();
});

test("reselecting a tab preserves its committed animation and an unrelated pending main navigation", async () => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
  render(<AcademicWorkspace session={session} onAsk={vi.fn()} />);
  await screen.findByRole("tab", { name: "课表" });
  const { updates, skipped } = holdTabSnapshots();
  await userEvent.click(screen.getByRole("tab", { name: "成绩" }));
  act(() => updates[0]());
  await userEvent.click(screen.getByRole("tab", { name: "成绩" }));
  expect(skipped).not.toHaveBeenCalled();
  const navigate = vi.fn();
  await workspaceTransition.run(navigate);
  skipped.mockClear();
  await userEvent.click(screen.getByRole("tab", { name: "成绩" }));
  expect(skipped).not.toHaveBeenCalled();
  act(() => updates[1]());
  expect(navigate).toHaveBeenCalledTimes(1);
});
