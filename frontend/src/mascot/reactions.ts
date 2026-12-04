import { petLine, type PetLineKey } from "./lines";
import type { PetSkin } from "./preferences";
import type { ActorAction } from "./runtime/actor.js";

type Reaction = { message: string; action: ActorAction; skin?: PetSkin; cameo?: "egg" | "mouse" };

const scenes = {
  course: { action: "look" }, transcript: { action: "think" }, schedule: { action: "think" },
  classroom: { action: "look" }, activities: { action: "look" }, program: { action: "think" },
  faculty: { action: "look", skin: "scholar" }, web: { action: "look" },
  searching: { action: "look" }, composing: { action: "think" },
} as const satisfies Partial<Record<PetLineKey, Omit<Reaction, "message">>>;

export type PetScene = keyof typeof scenes;

// The live SSE action notes use the Chinese labels from _tool_action_name;
// structured tables and earlier streams use the stable tool identifiers.
const toolLabels: Partial<Record<PetScene, readonly string[]>> = {
  course: ["get_course_reviews", "recommend_courses", "compare_courses", "search_courses", "取更多学生评课", "课程推荐", "课程对比", "课程搜索"],
  transcript: ["query_grade", "query_grades", "calc_gpa", "成绩", "绩点"],
  schedule: ["query_schedule", "query_daily_schedule", "query_exam", "get_day_view", "get_week_view", "课表", "某天课表", "考试安排", "日视图", "周视图"],
  classroom: ["find_empty_room", "空教室"],
  activities: ["query_activities", "get_my_young_overview", "get_my_young_pending", "recommend_activities", "青春科大第二课堂活动查询", "本人五育学时与兴趣标签", "本人待参与活动"],
  faculty: ["query_faculty_and_org", "search_faq", "官方师资与实验室", "校园知识库"],
  web: ["search_web", "公开网页"],
  program: ["get_program", "query_program", "query_program_courses", "query_program_progress", "get_my_program", "get_program_progress", "培养方案", "培养方案-我的方案", "培养进度"],
};

const sceneByTool = new Map<string, PetScene>();
for (const [key, labels] of Object.entries(toolLabels)) {
  for (const label of labels) sceneByTool.set(label, key as PetScene);
}

function sceneReaction(scene: PetScene): Reaction {
  return { ...scenes[scene], message: petLine(scene) };
}

export function isQuestionEasterAction(action?: ActorAction): boolean {
  return action === "laugh" || action === "confused" || action === "sway";
}

/** Only a fixed caption/action leaves this function. The original question stays in chat. */
export function questionReaction(question: string): Reaction {
  if (/中国奶蛙大学|奶龙科学技术大学/.test(question)) return { action: "laugh", message: petLine("universityEgg") };
  if (question.includes("遇事不决量子力学")) return { action: "confused", message: petLine("quantumEgg") };
  if (question.includes("不要命的上科大")) return { action: "sway", message: petLine("ustcEgg") };
  if (/评课|选课|水课|推荐课程|课程推荐|课程对比/.test(question)) return sceneReaction("course");
  if (/活动|二课|第二课堂|学时|青春科大/.test(question)) return sceneReaction("activities");
  if (/教室|自习/.test(question)) return sceneReaction("classroom");
  if (/课表|课程安排|上课|考试/.test(question)) return sceneReaction("schedule");
  if (/成绩|绩点|\bgpa\b/i.test(question)) return sceneReaction("transcript");
  if (/导师|实验室|课题组|校园知识库/.test(question)) return sceneReaction("faculty");
  if (/学分|培养方案/.test(question)) return sceneReaction("program");
  if (/代码|编程|调试|程序员|\b(?:python|javascript|typescript|rust|java|coding)\b|C\+\+/i.test(question)) return { action: "think", skin: "coder", message: petLine("code") };
  return { action: "think", message: petLine("think") };
}

/** A run can report the same operation in a plan, completion note and repeated tables. */
function takeScene(scene: PetScene | undefined, seen?: Set<PetScene>): Reaction | null {
  if (!scene || seen?.has(scene)) return null;
  seen?.add(scene);
  const reaction = sceneReaction(scene);
  return scene === "classroom" ? { ...reaction, cameo: "mouse" } : reaction;
}

export function toolReaction(tool: string, seen?: Set<PetScene>): Reaction | null {
  return takeScene(sceneByTool.get(tool), seen);
}

export function stageReaction(stage: string, note: string, seen?: Set<PetScene>): Reaction | null {
  if (stage === "action") {
    const names = note.match(/^(?:正在查询|已确定并行查询)[：:]\s*(.+)$/)?.[1] ?? note.match(/^已获取(.+)结果$/)?.[1] ?? note;
    const candidates = names.split(/\s*(?:、|\+)\s*/).map(name => sceneByTool.get(name.trim()));
    // For parallel queries the classroom cameo has a single opportunity, even without a result table.
    const scene = candidates.find(name => name === "classroom") ?? candidates.find(name => name);
    return takeScene(scene, seen);
  }
  if (stage === "web_search" || stage === "web_searching") return takeScene("web", seen);
  if (["searching", "evidence", "fetching"].includes(stage)) return takeScene("searching", seen);
  if (["answering", "compose", "composing"].includes(stage)) return takeScene("composing", seen);
  return null;
}

/** Called only at a quiet idle opportunity. Local clock windows are half-open. */
export function ambientReaction(date = new Date(), random = Math.random): Reaction | null {
  const month = date.getMonth() + 1;
  const day = month * 100 + date.getDate();
  const exam = month === 1 || month === 6 || day > 1215;
  const selection = (day >= 220 && day <= 310) || (day >= 820 && day <= 915);
  if ((exam || selection) && random() < 0.2) {
    return { action: "think", skin: "scholar", message: petLine(exam ? "examSeason" : "selectionSeason") };
  }
  const minute = date.getHours() * 60 + date.getMinutes();
  if (minute >= 390 && minute < 510) return { action: "look", message: petLine("morning") };
  if ((minute >= 680 && minute < 780) || (minute >= 1035 && minute < 1125)) {
    return { action: "eat", skin: "slacker", cameo: "egg", message: petLine("eat") };
  }
  if (minute >= 1410 || minute < 210) return { action: "sleep", skin: "coder", message: petLine("late") };
  if (minute >= 840 && minute < 1020) return { action: "look", skin: "slacker", cameo: "mouse", message: petLine("afternoon") };
  return null;
}
