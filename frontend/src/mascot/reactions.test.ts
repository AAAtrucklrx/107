import { expect, test } from "vitest";
import { questionReaction, stageReaction, toolReaction } from "./reactions";

test("a question changes presentation without claiming a tool has run", () => {
  expect(questionReaction("第二课堂活动有什么").message).toBe("看看有什么相关活动。");
  expect(questionReaction("我的课表").message).toBe("看看你的课程安排。");
  expect(questionReaction("推荐空教室").action).toBe("look");
  expect(questionReaction("你好").message).toBe("让我想一想。");
});
test("only an actual known tool stage names its data source", () => {
  expect(stageReaction("action", "已确定并行查询：query_activities + find_empty_room")).toEqual({ message: "正在查看青春科大。", action: "look" });
  expect(toolReaction("find_empty_room")).toEqual({ message: "看看哪间教室正空着。", action: "look" });
  expect(toolReaction("query_schedule_suffix")).toBeNull();
  expect(toolReaction("get_my_young_pending")?.message).toBe("正在查看青春科大。");
});
test("server notes and user data are never echoed into pet bubbles", () => {
  expect(stageReaction("unknown", "学号私密数据与口令")).toBeNull();
  expect(stageReaction("answering", "学号私密数据与口令")).toEqual({ message: "在把答案整理清楚。", action: "think" });
});
