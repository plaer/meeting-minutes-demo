/**
 * 前后端契约：字段与 backend/app/schemas/minutes.py 的 `MinutesOut` 一一对应。
 * 改后端出参时先改这里，否则 TypeScript 会在页面上直接报错，不会静默错位。
 */

export interface ApiResponse<T> {
  code: number
  message: string
  data: T
  trace_id: string | null
}

export interface TimeInfo {
  iso: string
  date: string
  time: string
  timestamp: number
  timezone: string
}

export type MeetingStatus = 'completed' | 'processing' | 'draft'
export type ExtractStatus = 'none' | 'ok' | 'partial' | 'failed'

export interface Participant {
  name: string
  role: string
}

export interface MeetingListItem {
  id: string
  title: string
  topic: string
  date: string
  start_time: string
  duration_min: number
  status: MeetingStatus
  location: string
  doc_name: string
  participants_count: number
  items_count: number
  /** 录音链路状态；failed 表示录音还在、转写没成功 */
  audio_status?: TranscriptStatus
}

export interface MeetingDetail extends MeetingListItem {
  participants: Participant[]
  /** 会议原文（转写稿），溯源高亮就渲染在这段文本上 */
  transcript: string
  char_count: number
  has_minutes: boolean
  extract_status: ExtractStatus
  transcript_status?: TranscriptStatus
  audio?: AudioBrief | null
}

/** 录音转写的四态：草稿 → 校对过 → 已确认；失败可重试 */
export type TranscriptStatus = 'none' | 'draft' | 'corrected' | 'confirmed' | 'failed'

export interface AudioBrief {
  filename: string
  duration_sec: number
  provider: string
  transcript_status: TranscriptStatus
  url: string
}

export interface AudioSegment {
  text: string
  confidence: number
}

export interface AudioDetail extends AudioBrief {
  meeting_id: string
  mime: string
  size_bytes: number
  model: string
  initial_transcript: string
  segments: AudioSegment[]
  asr_error: string
  created_at: string
}

export interface MeetingCreateInput {
  title: string
  held_at: string
  participants: string[]
  transcript: string
}

export interface Paged<T> {
  items: T[]
  page: number
  page_size: number
  total: number
  /** 录音转写失败、被主列表隐藏的占位会议数量 */
  failed_count?: number
}

export type ItemType = 'decision' | 'open_issue' | 'action'
/** 溯源命中方式：精确 / 归一化后命中 / 模糊命中 / 未定位 */
export type TraceStatus = 'exact' | 'normalized' | 'fuzzy' | 'unresolved'
/** 负责人、截止时间的三态：原文明确 / 原文未提及 / 需人工确认 */
export type FieldStatus = '明确' | '未提及' | '待确认'

export interface Evidence {
  quote: string
  /** UTF-16 码元偏移，前端可直接 slice */
  start: number | null
  end: number | null
  status: TraceStatus
}

export interface MinuteItem {
  id: string
  type: ItemType
  text: string
  owner: string
  owner_status: FieldStatus
  due: string
  due_date: string
  due_status: FieldStatus
  due_estimated: boolean
  done: boolean
  /** 条目可信度：由原文溯源强度与负责人/截止完整度派生，0–1 */
  confidence: number
  /** 人工复核标记：有人改过 / 标过完成才变 reviewed */
  review_status: 'pending' | 'reviewed'
  note: string
  evidence: Evidence
}

export interface Minutes {
  meeting_id: string
  summary: string
  revision_no: number
  extract_status: ExtractStatus
  prompt_version: string
  model_name: string
  warnings: string[]
  decisions: MinuteItem[]
  open_issues: MinuteItem[]
  action_items: MinuteItem[]
  updated_at: string
}

export interface ItemPatch {
  text?: string
  owner?: string
  due?: string
  note?: string
  done?: boolean
  /** 乐观锁：带上当前版本号，服务端版本变了会返回 40901 */
  revision_no?: number
}

export interface ExportResult {
  filename: string
  content_type: string
  content: string
  /** 文本导出是 utf-8；Word / Excel 是 base64，前端需先解码再下载 */
  encoding: 'utf-8' | 'base64'
}

/** 审计记录：证明「哪些是人改的、原来是什么」 */
export interface AuditEntry {
  id: number
  action: string
  item_id: string
  before: string
  after: string
  created_at: string
}

// ---------------------------------------------------------------- T2：项目

export type ProposalKind = 'fact' | 'task' | 'new_project' | 'conflict' | 'unresolved'
export type ProposalStatus = 'pending' | 'accepted' | 'rejected' | 'stale'
export type FactStatus = 'active' | 'superseded' | 'conflict'

export interface ProjectCounts {
  facts: number
  tasks: number
  changes: number
  meetings: number
  pending: number
}

export interface ProjectSummary {
  id: string
  name: string
  goal: string
  status: string
  highlights: { label: string; value: string; status: FactStatus }[]
  counts: ProjectCounts
  updated_at: string
}

export interface ProjectFact {
  id: number
  category: string
  label: string
  value: string
  status: FactStatus
  source_meeting_id: string
  source_meeting_title: string
  evidence_quote: string
  note: string
  updated_at: string
}

export interface ProjectTask {
  id: number
  text: string
  owner: string
  owner_status: FieldStatus
  due: string
  due_status: FieldStatus
  done: boolean
  meeting_id: string
  meeting_title: string
  evidence_quote: string
}

export interface ProjectChange {
  id: number
  kind: 'fact_update' | 'task_add' | 'conflict' | 'project_create' | string
  label: string
  old_value: string
  new_value: string
  reason: string
  meeting_id: string
  meeting_title: string
  created_at: string
}

export interface ProjectProposal {
  id: number
  meeting_id: string
  meeting_title: string
  project_id: string
  project_name: string
  kind: ProposalKind
  category: string
  label: string
  value: string
  old_value: string
  evidence_quote: string
  source_item_id: string
  note: string
  status: ProposalStatus
  /** 生成后纪要 / 转写又变了，这条提案不能再写入 */
  stale?: boolean
  created_at: string
}

export interface ProjectDetail {
  id: string
  name: string
  goal: string
  scope: string
  status: string
  facts: ProjectFact[]
  tasks: ProjectTask[]
  changes: ProjectChange[]
  meetings: { id: string; title: string; date: string; pending_count?: number }[]
  pending_proposals: ProjectProposal[]
  updated_at: string
}

export interface MeetingBundle {
  projects: { id: string; name: string }[]
  proposals: ProjectProposal[]
  all_projects: { id: string; name: string }[]
}

export interface AnalyzeResult {
  meeting_id: string
  created: number
  skipped: number
  dropped: number
  prompt_version: string
  proposals: ProjectProposal[]
}

export interface ProposalDecision {
  project_id?: string
  new_project_name?: string
  value?: string
}
