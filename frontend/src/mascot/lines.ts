/** Only approved presentation copy is retained here. No questions, account data or tool output. */
export const petLines = {
  poke: ["别戳了，作业写完了吗", "干嘛", "闲的，有这功夫不如去也西湖看黑天鹅", "再戳也没法帮你算不确定度"],
  headpress: ["轻点，本来就不太聪明", "按扁了也不会给你调分", "刚做完大雾实验心情不好？", "松手"],
  laugh: ["哈哈哈哈哈", "笑完记得交报告", "笑这么开心，4.3了？"],
  lying: ["能躺着绝不坐着，点我起来", "别催，缓两秒"],
  drag: ["去哪，高新还是本部", "别晃，比校车还颠"],
  hop: ["行，就这吧", "换个地方继续摸鱼"],
  dock: ["先靠边，不挡你", "有事叫我"],
  undock: ["在呢", "什么事"],
  combo: ["这手速，抢课的时候怎么没见你用上", "GPA多少啊这么闲"],
  comboEgg: ["别点了，叫奶蛋来陪你"],
  sleep: ["先眯会儿", "勿扰，已休眠"],
  wake: ["醒了，早八没迟到吧", "干嘛，出分了？"],
  course: ["帮你翻评课社区，看看是不是毫克", "又挑水课呢，让我看看哪门不拴人", "进会员制餐厅前，先看清给分再说", "帮你避避雷，2学分4学分任务的可别选"],
  grade: ["少废话你GPA多少", "别抖，先看看有没有被两面包夹芝士", "4.3dl 还是 3.3 选手，开奖了"],
  transcript: ["深呼吸，正在翻成绩单", "帮你算绩点，别慌"],
  schedule: ["翻下课表，看看明天有没有早八", "查一下几点上课，高新的话记得留40分钟坐校车", "看看考试排在哪天，别临场才发现"],
  classroom: ["看看一教二教哪间还空着", "帮你找自习室，总比在宿舍躺着强", "正在扫楼，稍等"],
  mouse: ["替你去二教瞅了一眼"],
  activities: ["看看青春科大又发什么学时了", "帮你刷二课，凑学时要紧", "查下有没有顺路的活动"],
  faculty: ["帮你翻翻学院和课题组资料", "查导师呢，进组前多打听打听没错", "遇事不决，先查校内资料"],
  web: ["校内没写，我出去搜一圈", "帮你联网核对一下，别轻信二手传言"],
  complete: ["查好了，自己看", "都在这了", "搞定，下一个问题"],
  error: ["没连上，再试一次", "没查到，换个说法问我"],
  morning: ["早八人，别睡回笼觉了", "起这么早，卷王？", "出门看看天气，别又淋着去一教"],
  eat: ["到饭点了，再不去食堂排长队", "东区西区吃啥，总不会在北区挨饿吧", "干饭要紧，富哥 V 我 50 也行"],
  late: ["这个点还不睡，又赶大雾报告？", "不要命的上科大，差不多得了早点睡", "再熬明天早八直接寄"],
  examSeason: ["考试周了，少刷手机多刷往年题", "别慌，至少还能抢救一下"],
  selectionSeason: ["选课季，祝你抽签全中，避开现代科举", "先看评课再下手，别冲动进会员制餐厅"],
  universityEgg: ["纠正一下，矿大才是中国奶蛙大学，咱们这儿叫奶龙科学技术大学（整活非官方）"],
  quantumEgg: ["量子力学也救不了明天早八"],
  ustcEgg: ["话是这么说，饭还是得吃，觉还是得睡，耍起先"],
  afternoon: ["发会儿呆", "下午了，歇两分钟"],
  sway: ["站久了，活动一下"], look: ["在看"], blink: ["收到"], think: ["等我想想"],
  celebrate: ["这事成了"], confused: ["等会儿，我捋一下"], program: ["翻下培养方案"],
  searching: ["找份资料核对一下"], composing: ["在整理答案"], code: ["我看看这段代码"],
  moveTip: ["拖到屏边，我就靠边"], idle: ["在这儿"], academic: ["课表在这儿"], profile: ["设置在这儿"], campus: ["去校园逛一圈"],
  activityPage: ["看看最近的活动"], navigate: ["跟上了"], cancelled: ["停了"], recall: ["到了"],
  intro: ["先连学校账号"], opening: ["等学校页面打开"], school: ["在学校页面完成验证"],
  sync: ["在同步校园数据"], welcome: ["回来了"], loginError: ["学校账号没连上，再试一次"],
  offline: ["离线了，联网后再查"], loginRequired: ["连上学校账号就能查了"],
} as const;

export type PetLineKey = keyof typeof petLines;

/** Draw uniformly from distinct alternatives whenever the pool offers one. */
export function pickLine(pool: readonly string[], lastLine?: string): string {
  const candidates = [...new Set(pool)].filter(line => line !== lastLine);
  if (!candidates.length) return pool[0] ?? "";
  return candidates[Math.floor(Math.random() * candidates.length)];
}

const lastLines = new Map<PetLineKey, string>();

export function petLine(key: PetLineKey): string {
  const line = pickLine(petLines[key], lastLines.get(key));
  lastLines.set(key, line);
  return line;
}
