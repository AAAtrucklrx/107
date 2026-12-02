import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { HomeWelcome } from "./HomeWelcome";

test("visitors can navigate to public research and campus questions with the keyboard", async () => {
  const user = userEvent.setup();
  const select = vi.fn();
  render(<HomeWelcome personal={false} onSelectPrompt={select} />);

  await user.tab();
  expect(screen.getByRole("tab", { name: "常用速查", selected: true })).toHaveFocus();
  await user.keyboard("{ArrowRight}");
  expect(await screen.findByRole("tab", { name: "学业选课", selected: true })).toHaveFocus();
  expect(screen.getByRole("button", { name: "本学期校历" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "成绩与 GPA" })).toBeNull();
  await user.keyboard("{ArrowRight}");
  const research = await screen.findByRole("tabpanel", { name: "科研与导师" });
  await user.click(within(research).getByRole("button", { name: "按方向找导师" }));
  expect(select).toHaveBeenLastCalledWith("科大有哪些研究人工智能的导师？请列出研究方向和院系主页来源。");
  await user.click(screen.getByRole("tab", { name: "校园办事与通知" }));
  await user.click(screen.getByRole("button", { name: "近期校园通知" }));
  expect(select).toHaveBeenLastCalledWith("中国科大最近有哪些本科教学通知？请列出发布日期和官方来源。");
  expect(select).toHaveBeenCalledTimes(2);
});

test("personal academic examples follow the current session capability", async () => {
  const user = userEvent.setup();
  const select = vi.fn();
  const { rerender } = render(<HomeWelcome personal onSelectPrompt={select} />);
  await user.click(screen.getByRole("tab", { name: "学业选课" }));
  await user.click(screen.getByRole("button", { name: "成绩与 GPA" }));
  expect(select).toHaveBeenCalledWith("请汇总我的成绩与 GPA，并标明数据来源和仍然缺失的信息。");

  rerender(<HomeWelcome personal={false} onSelectPrompt={select} />);
  expect(screen.queryByRole("button", { name: "成绩与 GPA" })).toBeNull();
  expect(screen.getByRole("button", { name: "本学期校历" })).toBeVisible();
});
