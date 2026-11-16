import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StructuredResult } from "./StructuredResult";
import type { StructuredBlock } from "../types";

const table: StructuredBlock = {
  title: "选课明细", source_tool: "query_course_selection", columns: ["课程", "教师", "学分", "上课时间", "地点"],
  rows: Array.from({ length: 25 }, (_, i) => [`合成课程${i + 1}`, `教师${i + 1}`, "3", `第${i + 1}周 14:00–15:35`, `教室${i + 1}`]),
  row_questions: Array.from({ length: 25 }, (_, i) => `点评合成课程${i + 1}`),
};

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
