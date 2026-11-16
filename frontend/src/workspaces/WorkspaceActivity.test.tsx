import * as Tabs from "@radix-ui/react-tabs";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { vi } from "vitest";
import { Select } from "../ui/Select";
import { ConfirmDialog } from "../components/WorkspacePrimitives";
import { RetainedTabContent, useTabScroll, WorkspacePanel } from "./WorkspaceActivity";

function TabsExample() {
  const [tab, setTab] = useState("one");
  const scroll = useTabScroll(tab);
  return <Tabs.Root value={tab} onValueChange={setTab}>
    <Tabs.List><Tabs.Trigger value="one">第一页</Tabs.Trigger><Tabs.Trigger value="two">第二页</Tabs.Trigger></Tabs.List>
    <div {...scroll} data-testid="tab-scroll">
      <RetainedTabContent value="one" activeValue={tab}><input aria-label="第一页草稿" /></RetainedTabContent>
      <RetainedTabContent value="two" activeValue={tab}><input aria-label="第二页草稿" /></RetainedTabContent>
    </div>
  </Tabs.Root>;
}

test("lazy workspace visits preserve drafts and independent tab scroll positions", async () => {
  const { rerender } = render(<WorkspacePanel active={false}><TabsExample /></WorkspacePanel>);
  expect(screen.queryByLabelText("第一页草稿")).not.toBeInTheDocument();
  rerender(<WorkspacePanel active><TabsExample /></WorkspacePanel>);
  await userEvent.type(screen.getByLabelText("第一页草稿"), "保留草稿");
  const scroller = screen.getByTestId("tab-scroll");
  fireEvent.scroll(scroller, { target: { scrollTop: 164 } });
  await userEvent.click(screen.getByRole("tab", { name: "第二页" }));
  expect(scroller.scrollTop).toBe(0);
  fireEvent.scroll(scroller, { target: { scrollTop: 82 } });
  await userEvent.click(screen.getByRole("tab", { name: "第一页" }));
  expect(scroller.scrollTop).toBe(164);
  expect(screen.getByLabelText("第一页草稿")).toHaveValue("保留草稿");
  rerender(<WorkspacePanel active={false}><TabsExample /></WorkspacePanel>);
  scroller.scrollTop = 0;
  rerender(<WorkspacePanel active><TabsExample /></WorkspacePanel>);
  expect(scroller.scrollTop).toBe(164);
  await userEvent.click(screen.getByRole("tab", { name: "第二页" }));
  expect(scroller.scrollTop).toBe(82);
});

test("leaving a workspace closes portaled selectors and confirmations permanently", async () => {
  const children = <><Select aria-label="选择学期" value="one" onValueChange={vi.fn()}><option value="one">第一学期</option></Select>
    <ConfirmDialog trigger={<button>清理</button>} title="确认清理" description="需要确认" confirmLabel="确认" onConfirm={vi.fn()} /></>;
  const { rerender } = render(<WorkspacePanel active>{children}</WorkspacePanel>);
  await userEvent.click(screen.getByRole("button", { name: "选择学期" }));
  expect(screen.getByRole("menu")).toBeVisible();
  rerender(<WorkspacePanel active={false}>{children}</WorkspacePanel>);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  rerender(<WorkspacePanel active>{children}</WorkspacePanel>);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "清理" }));
  expect(screen.getByRole("dialog", { name: "确认清理" })).toBeVisible();
  rerender(<WorkspacePanel active={false}>{children}</WorkspacePanel>);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  rerender(<WorkspacePanel active>{children}</WorkspacePanel>);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
