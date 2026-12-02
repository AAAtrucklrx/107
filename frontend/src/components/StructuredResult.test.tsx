import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StructuredResult } from "./StructuredResult";
import type { StructuredBlock } from "../types";

const table: StructuredBlock = {
  title: "选课明细", source_tool: "query_course_selection", columns: ["课程", "教师", "学分", "上课时间", "地点"],
  rows: Array.from({ length: 25 }, (_, i) => [`合成课程${i + 1}`, `教师${i + 1}`, "3", `第${i + 1}周 14:00–15:35`, `教室${i + 1}`]),
  row_questions: Array.from({ length: 25 }, (_, i) => `点评合成课程${i + 1}`),
};

test("campus previews and filtered notice details use the follow-up attached to the original row", async () => {
  const user = userEvent.setup();
  const onAsk = vi.fn();
  const faculty: StructuredBlock = {
    title: "官方师资、院系与实验室", source_tool: "query_faculty_and_org",
    columns: ["姓名 / 名称", "院系 / 上级单位", "职称 / 类型", "研究方向"],
    rows: [["张三", "示例学院", "副教授", "几何光学"], ["示例实验室", "示例学院", "", "光学"]],
    row_questions: ["请介绍张三导师的研究方向并查询评课评价。", "请介绍示例实验室并提供官方资料。"],
  };
  const titles = Array.from({ length: 7 }, (_, index) => `项目申报第${index + 1}批`);
  const notices: StructuredBlock = {
    title: "校内官方通知与公示", source_tool: "search_campus_notices",
    columns: ["标题", "发布部门", "发布日期", "摘要"],
    rows: titles.map(title => [title, "科研部", "2026-11-30", "材料须经院系审核。"]),
    row_questions: titles.map(title => `请介绍《${title}》的主要内容并提供官方通知链接。`),
  };
  render(<><StructuredResult table={faculty} onAsk={onAsk} /><StructuredResult table={notices} onAsk={onAsk} /></>);
  await user.click(screen.getByRole("button", { name: "点击追问：请介绍示例实验室并提供官方资料。" }));
  expect(onAsk).toHaveBeenLastCalledWith("请介绍示例实验室并提供官方资料。");
  await user.click(screen.getByRole("button", { name: "查看全部数据（7 条）" }));
  const dialog = within(screen.getByRole("dialog", { name: notices.title }));
  await user.type(dialog.getByRole("searchbox"), "第7批");
  await user.click(dialog.getByText("项目申报第7批"));
  expect(dialog.getByText("材料须经院系审核。")).toBeVisible();
  await user.click(dialog.getByRole("button", { name: "继续追问这条结果" }));
  expect(onAsk).toHaveBeenLastCalledWith("请介绍《项目申报第7批》的主要内容并提供官方通知链接。");
});

test("details paginate without losing final rows, filter hidden fields, and keep focus on close", async () => {
  render(<StructuredResult table={table} />);
  const trigger = screen.getByRole("button", { name: "查看全部数据（25 条）" });
  await userEvent.click(trigger);
  const dialog = screen.getByRole("dialog", { name: table.title });
  expect(within(dialog).queryByText("合成课程25")).not.toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "继续显示（剩余 5 条）" }));
  expect(within(dialog).getByText("合成课程25")).toBeVisible();
  const search = within(dialog).getByRole("searchbox", { name: "筛选结果" });
  await userEvent.type(search, "教室25");
  expect(within(dialog).getByRole("status")).toHaveTextContent("找到 1 条，共 25 条");
  await userEvent.click(within(dialog).getByText("合成课程25"));
  expect(within(dialog).getByText("第25周 14:00–15:35")).toBeVisible();
  await userEvent.clear(search);
  await userEvent.type(search, "不存在的课程");
  expect(within(dialog).getByText("没有匹配的结果，换个关键词试试。")).toBeVisible();
  await userEvent.keyboard("{Escape}");
  expect(trigger).toHaveFocus();
});

test("streamed card updates retain an open sheet and active filter", async () => {
  const view = render(<StructuredResult table={table} />);
  await userEvent.click(screen.getByRole("button", { name: "查看全部数据（25 条）" }));
  await userEvent.type(screen.getByRole("searchbox", { name: "筛选结果" }), "新增");
  view.rerender(<StructuredResult table={{ ...table, rows: [...table.rows, ["新增课程", "新教师", "2", "待定", "待定"]] }} />);
  expect(screen.getByRole("dialog", { name: table.title })).toBeVisible();
  expect(screen.getByRole("searchbox", { name: "筛选结果" })).toHaveValue("新增");
  expect(within(screen.getByRole("dialog")).getByText("新增课程")).toBeVisible();
});

test("discovery previews show reasons and workload with full evidence behind details", async () => {
  const discovery: StructuredBlock = {
    title: "发现适合你的课", source_tool: "recommend_courses",
    columns: ["课程", "教师", "适合原因", "作业负担", "考核与考勤", "评分·样本", "评课来源"],
    rows: Array.from({ length: 5 }, (_, i) => [`艺术课程${i + 1}`, "合成老师", "作业评价较少", "作业较少 · 28 条", "考勤暂无证据", "9.2分·30条", "https://icourse.club/course/101/"]),
  };
  render(<StructuredResult table={discovery} />);
  const card = screen.getByRole("region", { name: discovery.title });
  expect(within(card).getAllByText("作业评价较少")).toHaveLength(3);
  expect(within(card).getAllByText("作业较少 · 28 条")).toHaveLength(3);
  expect(within(card).queryByText("艺术课程4")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "查看全部数据（5 条）" }));
  const dialog = screen.getByRole("dialog");
  await userEvent.click(within(dialog).getByText("艺术课程5"));
  const expanded = within(dialog).getByText("艺术课程5").closest("details")!;
  expect(within(expanded).getByText("考勤暂无证据")).toBeVisible();
  expect(within(expanded).getByRole("link", { name: "查看评课来源" })).toHaveAttribute("href", "https://icourse.club/course/101/");
});
