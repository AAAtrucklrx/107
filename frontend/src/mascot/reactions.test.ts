import { afterEach, expect, test, vi } from "vitest";
import { petLine, petLines, pickLine, type PetLineKey } from "./lines";
import { ambientReaction, questionReaction, stageReaction, toolReaction, type PetScene } from "./reactions";

afterEach(() => vi.restoreAllMocks());

test("one draw skips the previous value, including duplicate entries and a constant RNG", () => {
  vi.spyOn(Math, "random").mockReturnValue(0);
  expect(pickLine([], "A")).toBe("");
  expect(pickLine(["A", "A"], "A")).toBe("A");
  expect(pickLine(["A", "A", "B"], "A")).toBe("B");
  for (const key of Object.keys(petLines) as PetLineKey[]) {
    if (petLines[key].length < 2) continue;
    const last = petLine(key);
    expect(petLine(key)).not.toBe(last);
  }
});

test.each([
  ["第二课堂活动有什么", "activities"], ["我的课表", "schedule"],
  ["去哪找空教室", "classroom"], ["GPA 多少", "transcript"], ["导师介绍", "faculty"],
  ["推荐一门水课", "course"], ["评课社区怎么说", "course"], ["选课推荐", "course"], ["你好", "think"],
] as const)("question %s uses the %s pool", (question, key) => {
  const reaction = questionReaction(question);
  expect(petLines[key]).toContain(reaction.message);
  expect(reaction.cameo).toBeUndefined();
});

test.each([
  ["get_course_reviews", "course"], ["recommend_courses", "course"], ["compare_courses", "course"], ["search_courses", "course"],
  ["query_faculty_and_org", "faculty"], ["search_faq", "faculty"], ["search_web", "web"],
  ["find_empty_room", "classroom"], ["query_grade", "transcript"], ["query_grades", "transcript"], ["calc_gpa", "transcript"],
  ["query_schedule", "schedule"], ["query_daily_schedule", "schedule"], ["query_exam", "schedule"],
  ["get_day_view", "schedule"], ["get_week_view", "schedule"], ["query_activities", "activities"],
  ["get_my_young_overview", "activities"], ["get_my_young_pending", "activities"], ["recommend_activities", "activities"],
] as const)("tool %s maps to the %s pool", (tool, key) => {
  expect(petLines[key]).toContain(toolReaction(tool)?.message);
});

test("real Chinese tool notes and replayed tables produce one cue per scene per request", () => {
  const seen = new Set<PetScene>();
  const plan = "正在查询：官方师资与实验室、空教室";
  expect(stageReaction("action", plan, seen)).toMatchObject({ action: "look", cameo: "mouse" });
  expect(stageReaction("action", plan, seen)).toBeNull();
  expect(stageReaction("action", "已获取空教室结果", seen)).toBeNull();
  expect(toolReaction("find_empty_room", seen)).toBeNull();
  expect(toolReaction("query_faculty_and_org", seen)).toMatchObject({ skin: "scholar" });
  expect(stageReaction("action", "已获取官方师资与实验室结果", seen)).toBeNull();
  expect(petLines.web).toContain(stageReaction("action", "正在查询：公开网页", seen)?.message);
  expect(petLines.course).toContain(stageReaction("action", "已确定并行查询：get_course_reviews", seen)?.message);
  expect(petLines.classroom).toContain(toolReaction("find_empty_room", new Set())?.message);
});

test("unknown identifiers and arbitrary stage text stay out of pet bubbles", () => {
  expect(toolReaction("query_schedule_suffix")).toBeNull();
  expect(stageReaction("unknown", "学号私密数据与口令")).toBeNull();
  expect(stageReaction("action", "私密的话提到校园知识库")).toBeNull();
  expect(petLines.composing).toContain(stageReaction("answering", "学号私密数据与口令")?.message);
});

test.each([
  ["中国奶蛙大学", "laugh", "universityEgg"], ["奶龙科学技术大学", "laugh", "universityEgg"],
  ["遇事不决量子力学", "confused", "quantumEgg"], ["不要命的上科大", "sway", "ustcEgg"],
] as const)("embedded Easter phrase %s selects one fixed cue ahead of course keywords", (phrase, action, key) => {
  expect(questionReaction("选课之前问一句" + phrase + "是啥")).toEqual({ action, message: petLines[key][0] });
});

test("faculty and code present temporary outfits and never suggest the manual-only artwork", () => {
  expect(toolReaction("search_faq")?.skin).toBe("scholar");
  expect(questionReaction("帮我看下这段代码").skin).toBe("coder");
});

test.each([
  [6, 29, null], [6, 30, "morning"], [8, 29, "morning"], [8, 30, null],
  [11, 19, null], [11, 20, "eat"], [12, 59, "eat"], [13, 0, null],
  [14, 0, "afternoon"], [17, 14, null], [17, 15, "eat"], [18, 44, "eat"], [18, 45, null],
  [23, 29, null], [23, 30, "late"], [0, 0, "late"], [3, 29, "late"], [3, 30, null],
] as const)("quiet clock window at %i:%i uses %s", (hour, minute, key) => {
  const reaction = ambientReaction(new Date(2026, 3, 1, hour, minute));
  if (key === null) expect(reaction).toBeNull();
  else expect(petLines[key]).toContain(reaction?.message);
  if (key === "eat") expect(reaction).toMatchObject({ action: "eat", skin: "slacker", cameo: "egg" });
  if (key === "late") expect(reaction).toMatchObject({ action: "sleep", skin: "coder" });
  if (key === "afternoon") expect(reaction).toMatchObject({ skin: "slacker", cameo: "mouse" });
});

test.each([
  [1, 31, "examSeason"], [6, 1, "examSeason"], [12, 15, null], [12, 16, "examSeason"],
  [2, 19, null], [2, 20, "selectionSeason"], [3, 10, "selectionSeason"], [3, 11, null],
  [8, 19, null], [8, 20, "selectionSeason"], [9, 15, "selectionSeason"], [9, 16, null],
] as const)("season on %i/%i may mix in %s", (month, day, key) => {
  const date = new Date(2026, month - 1, day, 10);
  const reaction = ambientReaction(date, () => 0);
  if (key) {
    expect(petLines[key]).toContain(reaction?.message);
    expect(reaction?.skin).toBe("scholar");
  } else expect(reaction).toBeNull();
  expect(ambientReaction(date, () => 0.9)).toBeNull();
});
