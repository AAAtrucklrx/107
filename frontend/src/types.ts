export type Workspace = "chat" | "academic" | "campus" | "activities" | "profile";
export type RetrievalMode = "auto" | "web" | "local";
export type Theme = "light" | "dark";

export interface PublicConfig {
  environment: "development" | "competition" | "production";
  auth_mode: "anonymous" | "demo" | "cas";
  version: string;
  features: {
    chat: boolean;
    web_search: boolean;
    personal_workspace: boolean;
    review_workspace: boolean;
    ingestion_worker: boolean;
    demo_reset_enabled?: boolean;
    school_sso?: boolean;
    cas_callback?: boolean;
    mobile_session_v2?: boolean;
  };
  time_budget_seconds: {
    search: number;
    evidence: number;
    generation: number;
    total: number;
  };
}

export interface Profile {
  id: string;
  name: string;
  major: string;
  grade: string;
  profile_source?: string;
  logged_in?: boolean;
}

export interface SchoolConnection { status: "connected" | "reconnect_required" | "unknown"; checked_at: number | null }

export interface SessionPayload {
  session_version?: 2;
  connections?: { jw: SchoolConnection; young: SchoolConnection };
  /** 方案 B：教务会话是否已由浏览器 cookie 托管（GET /auth/session） */
  jw_session?: boolean;
  /** 方案 B：登录后从教务取到的真实身份（学号/姓名/学院/专业/年级） */
  jw_identity?: { student_id?: string; name?: string; college?: string; major?: string; grade?: string };
  principal: {
    id: string | null;
    auth_mode: "anonymous" | "demo" | "cas";
    authenticated: boolean;
    profile: Profile | null;
    is_admin: boolean;
    review_namespace: "demo" | "production" | null;
  };
  capabilities: {
    public_chat: boolean;
    server_history: boolean;
    personal_academic: boolean;
    knowledge_review: boolean;
    production_publish: boolean;
  };
  csrf_token: string;
}

export interface StructuredBlock {
  title: string;
  columns: string[];
  rows: string[][];
  source_tool?: string;
  tool?: string;
  scope?: "account" | "public";
  range_label?: string;
  source_label?: string;
  fetched_at?: string | null;
  stale?: boolean;
  /** 与 rows 逐行对应，点击该行会把追问填进输入框。 */
  row_questions?: (string | null)[];
  /** 卡片级快捷追问按钮（如「<课程> 的评论原文」）。 */
  actions?: { label: string; question: string }[];
}

export interface Source {
  source_id: string;
  title: string;
  display_url: string | null;
  institution?: string;
  domain?: string;
  published_at: string | null;
  fetched_at: string | null;
  level: string;
  validity: string;
  citation: number | string;
  tags?: string[];
  excerpt?: string;
  excerpt_kind?: "local_chunk" | "web_page" | "search_snippet" | "link_only";
  excerpt_truncated?: boolean;
}

export interface Claim {
  claim_id: string;
  text: string;
  kind: "factual" | "recommendation" | "chitchat";
  status: "confirmed" | "attributed" | "conflict" | "insufficient" | "generated";
  verification_scope?: "answer" | "claim";
  evidence: Array<{
    source_id: string;
    evidence_type: "local" | "web" | "tool";
    relation: "supports" | "contradicts" | "context";
    excerpt_hash: string;
    citation: number;
    quote?: string;
    quote_truncated?: boolean;
  }>;
}

export interface SseEnvelope<T = Record<string, unknown>> {
  id: number;
  run_id: string;
  type: string;
  at: string;
  data: T;
}

export interface ThoughtStep {
  round: number;
  decision: string;
  reason: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  publicQuestionEligible?: boolean;
  publicContinuation?: string;
  createdAt: string;
  runId?: string;
  answerId?: string;
  mode?: RetrievalMode;
  stage?: string;
  stageMessage?: string;
  stages?: string[];
  /** login_required：后端 401 AUTH_REQUIRED（匿名问个人数据）——引导态，不是故障（P3-10） */
  status?: "streaming" | "completed" | "cancelled" | "failed" | "login_required";
  sources?: Source[];
  claims?: Claim[];
  limitations?: string[];
  terminalReason?: string;
  thoughts?: ThoughtStep[];
  structured?: StructuredBlock[];
  truncated?: boolean;
  editing?: boolean;
}

export interface ConversationSummary {
  conversation_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: Array<{
    message_id: string;
    role: "user" | "assistant";
    content: string;
    run_id?: string | null;
    metadata?: {
      answer_id?: string;
      mode?: RetrievalMode;
      claims?: Claim[];
      sources?: Source[];
      limitations?: string[];
      structured?: StructuredBlock[];
      terminal_reason?: string;
      truncated?: boolean;
    };
    created_at: string;
  }>;
}

export interface ChatRunCreated {
  run_id: string;
  conversation_id: string | null;
  requested_mode: RetrievalMode;
  effective_mode: RetrievalMode;
  events_url: string;
  public_question_eligible?: boolean;
}

export interface DataSource {
  kind: string;
  label: string;
  demo?: boolean;
  stale?: boolean;
}

export interface AcademicCourse {
  lesson_id?: string;
  lesson_code?: string;
  course_code?: string;
  course_name?: string;
  teacher?: string;
  credits?: number;
  time?: string;
  location?: string;
  semester?: string;
  meetings?: AcademicMeeting[];
}

export interface AcademicMeeting {
  teachers?: string[];
  meeting_id: string;
  weekday: number;
  day: string;
  week_numbers: number[];
  weeks: string;
  periods: number[];
  period_label: string;
  start_time: string;
  end_time: string;
  location: string;
  raw: string;
}

export interface AcademicUnparsedCourse extends AcademicCourse {
  reason: string;
  raw_schedule: string;
}

export interface GradeRecord {
  semester?: string;
  course_name?: string;
  credits?: number;
  score?: number | string | null;
  score_display?: number | string | null;
  grade_point?: number | null;
  can_see?: boolean | null;
  passed?: boolean | null;
  semester_id?: number;
  train_type_id?: number;
  course_code?: string;
  lesson_code?: string;
}

export interface AcademicAccountMetadata {
  schema_version?: 1;
  scope?: "account" | "demo";
  owner?: { student_id: string };
  fetched_at?: string;
}

export interface AcademicOverview extends AcademicAccountMetadata {
  grade_contract_version?: 2;
  transcript?: { id: number; name: string } | null;
  identity: Profile;
  metrics: {
    gpa: number | null;
    completed_credits: number | null;
    current_credits: number | null;
    grade_count: number;
    total_credits?: number | null;
    weighted_score?: number | null;
    arithmetic_score?: number | null;
    failed_credits?: number | null;
  };
  recent_grades: GradeRecord[];
  grades?: GradeRecord[];
  source: DataSource;
  limitations: string[];
}

export interface ProgramCourse {
  code?: string;
  name?: string;
  required?: string;
  credit?: number;
  term?: string;
  category?: string;
}

export interface ProgramModule {
  category?: string;
  required_credits?: number;
  course_count?: number;
}

export interface AcademicProgram extends AcademicAccountMetadata {
  grade_contract_version?: 2;
  program: {
    program_id?: string;
    name?: string;
    college?: string;
    grade?: string;
    personal?: boolean;
    source?: string;
    fallback_from_personal?: boolean;
    totalCredits?: number;
    total_credits?: number;
    modules?: ProgramModule[];
    courses?: ProgramCourse[];
    [key: string]: unknown;
  };
  progress: Record<string, unknown> | null;
  source: DataSource;
  banner: string | null;
  limitations: string[];
}

export interface AcademicCourses extends AcademicAccountMetadata {
  grade_contract_version?: 2;
  transcript?: { id: number; name: string } | null;
  courses: AcademicCourse[];
  grades: GradeRecord[];
  source: DataSource;
  limitations: string[];
}

export interface TeachWeekInfo {
  currentSemester: string;
  weekIndex: number;
  dayIndex: number;
  isInSemester: boolean;
  source: string;
}

export interface AcademicSchedule extends AcademicAccountMetadata {
  semester: string;
  semester_code: string;
  semester_start: string;
  semester_end?: string;
  /** JS weekday: 0=Sunday. Legacy payloads default to Monday. */
  week_start_day?: number;
  /** Teaching week -> ISO weekday (1=Monday, 7=Sunday) -> school date. */
  week_dates?: Record<string, Record<string, string>>;
  calendar_source?: "jw" | "configured";
  server_date?: string;
  server_weekday?: number;
  total_weeks: number;
  current_week: number | null;
  /** 教务官方当前教学周（CAS 登录用户；官方值已校准 current_week） */
  teach_week?: TeachWeekInfo | null;
  courses: AcademicCourse[];
  unparsed_courses: AcademicUnparsedCourse[];
  source: DataSource;
  limitations: string[];
}

export interface CampusServiceItem {
  name: string;
  url: string;
  description: string;
  category: string;
  featured: boolean;
  priority: number | null;
}

export interface CampusServices {
  items: CampusServiceItem[];
  categories: string[];
  source: DataSource;
}

export type CampusToolCategory = "study" | "life" | "information" | "community" | "other";
export type CampusToolApplicationStatus = "pending" | "approved" | "rejected";

export interface CampusToolItem {
  tool_id: string;
  application_id: string;
  name: string;
  description: string;
  display_description: string;
  category: CampusToolCategory;
  url: string;
  normalized_url: string;
  status: "active" | "unpublished";
  published_at: number;
  version: number;
}

export interface CampusToolsDirectory {
  items: CampusToolItem[];
  categories: CampusToolCategory[];
  source: DataSource;
}

export interface CampusToolApplication {
  application_id: string;
  applicant_principal_id: string;
  applicant_name_snapshot: string;
  name: string;
  description: string;
  display_description: string;
  category: CampusToolCategory;
  submitted_url: string;
  normalized_url: string;
  status: CampusToolApplicationStatus;
  decision_reason: string | null;
  reviewed_at: number | null;
  version: number;
  created_at: number;
  updated_at: number;
  tool_id: string | null;
  tool_status: "active" | "unpublished" | null;
  unpublish_reason: string | null;
  unread: boolean;
}

export interface CampusToolApplicationsMine {
  items: CampusToolApplication[];
  unread_count: number;
  namespace: "demo" | "production";
}

export interface CampusToolNotification {
  notification_id: string;
  notification_type: "tool_approved" | "tool_rejected" | "tool_unpublished";
  title: string;
  body: string;
  application_id: string;
  tool_id: string | null;
  read_at: number | null;
  created_at: number;
}

export interface CampusToolNotifications {
  items: CampusToolNotification[];
  namespace: "demo" | "production";
}

export interface ManagedCampusTool extends CampusToolItem {
  applicant_principal_id: string;
  applicant_name_snapshot: string;
  unpublished_by: string | null;
  unpublished_at: number | null;
  unpublish_reason: string | null;
}

export interface CampusToolAuditEntry {
  audit_id: string;
  actor_key: string;
  action: "application_submitted" | "application_approved" | "application_rejected" | "tool_unpublished";
  object_type: "application" | "tool" | "notification";
  object_id: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  reason: string | null;
  request_id: string;
  created_at: number;
}

export interface CampusActivity {
  id?: string | number;
  title?: string;
  name?: string;
  category?: string;
  /** Young's five-education module; unknown or absent values stay unclassified. */
  module?: string | null;
  description?: string;
  location?: string;
  start_time?: string;
  end_time?: string;
  deadline?: string;
  url?: string;
  [key: string]: unknown;
}

export interface CampusActivities {
  items: CampusActivity[];
  fetched_at?: string | null;
  source: DataSource;
  limitations?: string[];
}

export interface AccountActivities extends CampusActivities {
  schema_version: 1;
  scope: "account";
  owner: { student_id: string };
  fetched_at: string;
  complete: boolean;
  total: number;
  limitations: string[];
}

export type ReviewStatus =
  | "draft"
  | "in_review"
  | "approved"
  | "pending_publish"
  | "publish_failed"
  | "active"
  | "rejected"
  | "expired"
  | "revoked";

export interface ReviewItemSummary {
  item_id: string;
  title: string;
  status: ReviewStatus;
  scope: "campus" | "general";
  category: ReviewCategory;
  ttl_days: number;
  normalized_url: string;
  fetched_at: string | null;
  current_version: number;
  updated_at: number;
}

export type ReviewCategory = "announcement" | "dynamic_service" | "policy" | "stable_general";

export interface ReviewVersion {
  version_id: string;
  version_number: number;
  kind: "raw" | "model" | "human" | "approved";
  content_text: string;
  content_hash: string;
  actor_key: string;
  created_at: number;
}

export interface ReviewChunk {
  chunk_id: string;
  version_id: string;
  position: number;
  content_text: string;
  approval_status?: "pending" | "approved" | "rejected";
  approved: number | boolean;
  expires_at: number | null;
}

export interface ReviewPreReview {
  stability: string;
  sensitivity: string;
  duplication: string;
  relevance: string;
  reason: string;
  model: string;
  fallback_reason: string | null;
  level: string;
  category: ReviewCategory;
  auto_approve_eligible: boolean;
}

export interface ReviewItemDetail extends ReviewItemSummary {
  final_url: string;
  content_type: string;
  snapshot_hash: string;
  raw_snapshot: string;
  versions: ReviewVersion[];
  chunks: ReviewChunk[];
  diff: string;
  /** 进料预审四项判定（2026-09-17）；老条目没有这条审计时为 null。 */
  pre_review?: ReviewPreReview | null;
  /** 该条目是否由 system:auto 自动批准（与人工批准的区分标记）。 */
  auto_approved?: boolean;
}

export interface ReviewFeedbackSource {
  source_id?: string;
  title?: string;
  display_url?: string;
  domain?: string;
  level?: string;
}

/** 反馈对应的问答原文（后端 /admin/feedback/{id}/transcript）—— 2026-09-17 */
export interface ReviewFeedbackTranscript {
  feedback_id: number;
  run_id: string;
  question: string;
  answer: string;
  mode?: string;
  sources?: ReviewFeedbackSource[];
  limitations?: string[];
  created_at?: string | null;
}

export interface ReviewFeedback {
  id: number;
  answer_id: string;
  run_id: string;
  /** 反馈来源命名空间：demo / production / anonymous（未登录用户）—— P1-1 */
  namespace?: string;
  category: string;
  status: "open" | "in_progress" | "handled" | "ignored";
  created_at: string;
  handled_by?: string | null;
  handled_at?: string | null;
  resolution?: string;
  detail?: string;
  /** 该次回答实际用到的来源（反馈闭环的依据，2026-09-17） */
  sources?: ReviewFeedbackSource[];
}

export interface ReviewStats {
  namespace: "demo" | "production";
  window_seconds: number;
  items: Partial<Record<ReviewStatus, number>>;
  draft_backlog: number;
  active_items: number;
  ingested: number;
  dead: Record<string, number>;
  off_topic: number;
  pre_reviewed: number;
  auto_eligible: number;
  auto_approved: number;
  /** 自动批准运行时开关（2026-09-18）：enabled=生效值，override=是否被后台覆盖过 */
  auto_approve?: {
    enabled: boolean;
    default: boolean;
    override: boolean;
    updated_at?: number | null;
    updated_by?: string | null;
  };
  active_documents: number;
  /** 用户反馈质量信号（2026-09-17）；会话库统计失败时为 null */
  feedback?: {
    total: number;
    open: number;
    in_progress: number;
    handled: number;
    ignored: number;
    by_status: Record<string, number>;
    by_category: Record<string, number>;
    recent: number;
    window_days: number;
  } | null;
}

export interface GenerationState {
  namespace: "demo" | "production";
  active_generation_id: string | null;
  previous_generation_id: string | null;
  activated_at: number | null;
  can_rollback: boolean;
  publish_busy: boolean;
  /** 待导出的来源降级建议条数（P2-4）；旧后端/取不到时为 undefined */
  pending_proposals?: number | null;
}

export interface SourceTrustProposal {
  host: string;
  path_prefix: string;
  level: "official_primary" | "reliable_independent";
  institution: string;
  effective_from: string;
  rationale: string;
}

export interface ApiErrorShape {
  error: {
    code: string;
    message: string;
    fields?: string[];
  };
}

export type YoungSection = "profile" | "labels" | "pending_activities";
export interface YoungSectionState { status: "ok" | "unavailable"; fetched_at: string | null; complete: boolean; error?: string }
export interface YoungOverview {
  schema_version: 1;
  owner: { student_id: string };
  fetched_at: string;
  source: DataSource;
  profile: { total_hours: number | null; modules: Array<{ key: "virtue" | "wisdom" | "body" | "pretty" | "work"; name: string; hours: number | null; score: number | null }> };
  labels: Array<{ id: string | number; name: string; chosen_at: string | null }>;
  pending_activities: Array<{ id: string | number; item_id: string | number | null; name: string; start_time: string | null; end_time: string | null; state: string | number | null }>;
  sections: Record<YoungSection, YoungSectionState>;
  limitations: string[];
}
