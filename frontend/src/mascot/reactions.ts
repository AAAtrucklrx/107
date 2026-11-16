import type { MascotEvent } from "./events";

/** Presentation only: these hints never route a request or assert a tool result. */
export function questionReaction(question: string): Omit<MascotEvent, "type"> {
  if (/活动|第二课堂|学时|青春科大/.test(question)) return { message: "看看有什么相关活动。", action: "look" };
  if (/教室|自习/.test(question)) return { message: "找找适合自习的地方。", action: "look" };
  if (/课表|课程安排|上课/.test(question)) return { message: "看看你的课程安排。", action: "think" };
  if (/成绩|绩点|学分|培养方案|考试/.test(question)) return { message: "一起理理学业上的事。", action: "think" };
  return { message: "让我想一想。", action: "think" };
}

export function toolReaction(tool: string): Omit<MascotEvent, "type"> | null {
  if (/\b(query_activities|get_my_young_overview|get_my_young_pending|recommend_activities)\b/.test(tool)) return { message: "正在查看青春科大。", action: "look" };
  if (/\bfind_empty_room\b/.test(tool)) return { message: "看看哪间教室正空着。", action: "look" };
  if (/\b(query_schedule|query_daily_schedule)\b/.test(tool)) return { message: "翻翻你的课程安排。", action: "think" };
  if (/\b(query_grade|query_grades|calc_gpa|query_exam|get_program|query_program|query_program_courses|query_program_progress)\b/.test(tool)) return { message: "把学业数据整理给你。", action: "think" };
  return null;
}

export function stageReaction(stage: string, note: string): Omit<MascotEvent, "type"> | null {
  const tool = toolReaction(note);
  if (tool) return tool;
  if (["searching", "web_search", "web_searching", "evidence", "fetching"].includes(stage)) return { message: "去找找可核对的资料。", action: "look" };
  if (["answering", "compose", "composing"].includes(stage)) return { message: "在把答案整理清楚。", action: "think" };
  return null;
}
