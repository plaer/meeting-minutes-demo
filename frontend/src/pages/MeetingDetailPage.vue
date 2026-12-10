<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { onBeforeRouteLeave, RouterLink } from 'vue-router'

import { fetchMeeting } from '../api/meetings'
import {
  acceptProposal,
  analyzeMeeting,
  fetchMeetingBundle,
  rejectProposal,
} from '../api/projects'
import {
  deleteItem,
  exportMinutes,
  extractMinutes,
  fetchAudit,
  fetchMinutes,
  patchItem,
  patchSummary,
  promoteIssue,
  toggleAction,
  undoDeleteItem,
} from '../api/minutes'
import ContourPlot from '../components/ContourPlot.vue'
import type {
  AuditEntry,
  ExtractStatus,
  FieldStatus,
  MeetingBundle,
  MeetingDetail,
  MeetingStatus,
  MinuteItem,
  Minutes,
  ProjectProposal,
  TraceStatus,
  TranscriptStatus,
} from '../types'

const props = defineProps<{ id: string }>()

const statusText: Record<MeetingStatus, string> = {
  completed: '已生成',
  processing: '生成中',
  draft: '未生成',
}

const extractText: Record<ExtractStatus, string> = {
  none: '未生成',
  ok: '已生成',
  partial: '已生成，待复核',
  failed: '生成失败',
}

const traceText: Record<TraceStatus, string> = {
  exact: '原文原句',
  normalized: '原文匹配',
  fuzzy: '近似匹配',
  unresolved: '未定位',
}

const meeting = ref<MeetingDetail | null>(null)
const minutes = ref<Minutes | null>(null)
const loading = ref(true)
const extracting = ref(false)
const error = ref('')
const actionError = ref('')
const notice = ref('')
const pending = ref<Set<string>>(new Set())
const activeEvidence = ref<{ start: number; end: number } | null>(null)
const markRef = ref<HTMLElement | null>(null)

/**
 * 右侧栏是否跟随滚动。固定时整列吸附在顶部并在列内滚动，
 * 不会再压住下面的会议信息、项目与录音这些卡片。
 */
const PIN_KEY = 'meeting-detail.pin-side'
const pinnedSide = ref(true)
try {
  pinnedSide.value = localStorage.getItem(PIN_KEY) !== 'off'
} catch {
  // 隐私模式下 localStorage 不可用，保持默认值即可
}

function togglePinned(): void {
  pinnedSide.value = !pinnedSide.value
  try {
    localStorage.setItem(PIN_KEY, pinnedSide.value ? 'on' : 'off')
  } catch {
    // 存不下就只管当前这一次
  }
}

const edit = reactive({
  open: false,
  item: null as MinuteItem | null,
  text: '',
  owner: '',
  due: '',
  note: '',
  saving: false,
  error: '',
  original: { text: '', owner: '', due: '', note: '' },
})

/** 通用二次确认：删除、清空字段、覆盖式重新生成都走这里 */
const confirmBox = reactive({
  open: false,
  title: '',
  desc: '',
  okText: '确认',
  danger: false,
  action: null as null | (() => Promise<void>),
})

/** 最近一次删除，用于顶部「撤销删除」 */
const undoState = ref<{ id: string; text: string } | null>(null)

/** 摘要人工改写：摘要也是模型写的，写歪了要能改，但不能改空 */
const summaryEdit = reactive({ open: false, value: '', original: '', saving: false, error: '' })

/** 离开页面前检查：编辑弹窗 / 摘要弹窗里有没保存的改动 */
const editDirty = computed(
  () =>
    edit.open &&
    (edit.text !== edit.original.text ||
      edit.owner !== edit.original.owner ||
      edit.due !== edit.original.due ||
      edit.note !== edit.original.note),
)
const summaryDirty = computed(() => summaryEdit.open && summaryEdit.value !== summaryEdit.original)
const hasUnsaved = computed(() => editDirty.value || summaryDirty.value)

/** 变更记录：答辩时用来证明「哪一条是人改的、原来是什么」 */
const audit = ref<AuditEntry[]>([])

// T2：这场会议关联的项目 + 待写入提案 + 录音状态
const bundle = ref<MeetingBundle | null>(null)
const projectBusy = ref<number | null>(null)
const analyzing = ref(false)
const projectNotice = ref('')
const assign = reactive({
  open: false,
  proposal: null as ProjectProposal | null,
  mode: 'existing' as 'existing' | 'new',
  projectId: '',
  newName: '',
})

const transcriptText: Record<TranscriptStatus, string> = {
  none: '无录音',
  draft: '机器初稿，未校对',
  corrected: '已校对，未确认',
  confirmed: '文字已确认',
  failed: '转写失败',
}

const auditText: Record<string, string> = {
  extract: '生成纪要',
  edit_item: '人工修改条目',
  toggle_done: '更新行动项状态',
  delete_item: '删除条目',
  undo_delete: '撤销删除',
  edit_summary: '修改摘要',
  promote_issue: '议题转为决议',
  delete_meeting: '删除会议',
  restore_meeting: '恢复会议',
}

function auditLabel(entry: AuditEntry): string {
  return auditText[entry.action] ?? entry.action
}

async function loadBundle(): Promise<void> {
  try {
    bundle.value = await fetchMeetingBundle(props.id)
  } catch {
    bundle.value = null
  }
}

/** 项目更新只从「已生成的条目」出发；生成前先确认文字已确认，避免刚被门禁拦下 */
async function analyzeProjects(): Promise<void> {
  if (analyzing.value) return
  if (!hasMinutes.value) {
    error.value = '请先生成会议纪要，再提取项目更新建议。'
    return
  }
  if (meeting.value?.audio && meeting.value.transcript_status !== 'confirmed') {
    error.value = '录音转写尚未确认。请先完成校对并确认文字，再提取项目建议。'
    return
  }
  analyzing.value = true
  projectNotice.value = ''
  try {
    const result = await analyzeMeeting(props.id)
    projectNotice.value = `提取完成：新增 ${result.created} 条待确认建议，跳过 ${result.skipped} 条重复项。`
    await loadBundle()
  } catch (err) {
    projectNotice.value = `提取失败：${(err as Error).message}`
  } finally {
    analyzing.value = false
  }
}

async function acceptProjectProposal(proposal: ProjectProposal): Promise<void> {
  if (proposal.stale) {
    projectNotice.value = '该建议已过期：纪要或转写已更新，请重新提取。'
    return
  }
  if (proposal.kind === 'unresolved' || (!proposal.project_id && proposal.kind === 'fact')) {
    assign.proposal = proposal
    assign.mode = 'existing'
    assign.projectId = bundle.value?.all_projects[0]?.id ?? ''
    assign.newName = ''
    assign.open = true
    return
  }
  await doAcceptProposal(proposal, {})
}

async function doAcceptProposal(
  proposal: ProjectProposal,
  decision: { project_id?: string; new_project_name?: string },
): Promise<void> {
  projectBusy.value = proposal.id
  try {
    const result = await acceptProposal(proposal.id, decision)
    projectNotice.value = result.written === 'exists' ? '该内容已存在，未重复写入。' : `已写入：${proposal.label}`
    await loadBundle()
  } catch (err) {
    projectNotice.value = `写入失败：${(err as Error).message}`
  } finally {
    projectBusy.value = null
  }
}

async function rejectProjectProposal(proposal: ProjectProposal): Promise<void> {
  projectBusy.value = proposal.id
  try {
    await rejectProposal(proposal.id)
    projectNotice.value = '已标记为不写入，建议记录保留。'
    await loadBundle()
  } catch (err) {
    projectNotice.value = `操作失败：${(err as Error).message}`
  } finally {
    projectBusy.value = null
  }
}

async function confirmAssign(): Promise<void> {
  const proposal = assign.proposal
  if (!proposal) return
  if (assign.mode === 'new' && !assign.newName.trim()) {
    projectNotice.value = '请填写新项目名称。'
    return
  }
  const decision =
    assign.mode === 'new' ? { new_project_name: assign.newName.trim() } : { project_id: assign.projectId }
  assign.open = false
  await doAcceptProposal(proposal, decision)
}

function proposalKindText(kind: string): string {
  return (
    {
      fact: '事实补充',
      task: '任务建议',
      new_project: '新项目建议',
      conflict: '与既有信息冲突',
      unresolved: '归属待定',
    }[kind] ?? kind
  )
}

function proposalMiniStatus(proposal: ProjectProposal): string {
  if (proposal.stale) return '已过期，需重新提取'
  if (proposal.status === 'pending') return '待确认'
  if (proposal.status === 'accepted') return '已写入'
  if (proposal.status === 'stale') return '已过期'
  return '未采纳'
}

async function loadAudit(): Promise<void> {
  try {
    audit.value = await fetchAudit(props.id, 20)
  } catch {
    // 审计只是辅助展示，接口异常时静默，不打断主流程
    audit.value = []
  }
}

function askConfirm(options: {
  title: string
  desc: string
  okText?: string
  danger?: boolean
  action: () => Promise<void>
}): void {
  confirmBox.title = options.title
  confirmBox.desc = options.desc
  confirmBox.okText = options.okText ?? '确认'
  confirmBox.danger = options.danger ?? false
  confirmBox.action = options.action
  confirmBox.open = true
}

async function runConfirm(): Promise<void> {
  const action = confirmBox.action
  confirmBox.open = false
  confirmBox.action = null
  if (action) await action()
}

const doneCount = computed(
  () => minutes.value?.action_items.filter((item) => item.done).length ?? 0,
)
const hasMinutes = computed(
  () =>
    !!minutes.value &&
    minutes.value.extract_status !== 'none' &&
    minutes.value.extract_status !== 'failed',
)
const displayDuration = computed(() => {
  const audioSec = meeting.value?.audio?.duration_sec ?? 0
  if (audioSec > 0) return Math.max(1, Math.round(audioSec / 60))
  return meeting.value?.duration_min ?? 0
})
const isEmptyResult = computed(
  () =>
    hasMinutes.value &&
    !minutes.value?.summary &&
    !minutes.value?.decisions.length &&
    !minutes.value?.open_issues.length &&
    !minutes.value?.action_items.length,
)

/** 「质量体检」：把防脑补的成果量化，答辩时一眼能看出哪里需要人工补齐 */
const quality = computed(() => {
  const data = minutes.value
  if (!data || !hasMinutes.value) return null
  const items = [...data.decisions, ...data.open_issues, ...data.action_items]
  const unresolved = items.filter((item) => item.evidence.status === 'unresolved').length
  const actions = data.action_items
  return {
    total: items.length,
    traced: items.length - unresolved,
    unresolved,
    missingOwner: actions.filter((item) => item.owner_status === '未提及').length,
    pendingOwner: actions.filter((item) => item.owner_status === '待确认').length,
    missingDue: actions.filter((item) => item.due_status === '未提及').length,
    pendingDue: actions.filter((item) => item.due_status === '待确认').length,
    actions: actions.length,
  }
})

/** 保存前先算清楚「这次改动会让什么信息消失」，再决定要不要二次确认 */
const editRisks = computed(() => {
  const item = edit.item
  if (!item) return [] as string[]
  const risks: string[] = []
  if (item.owner && !edit.owner.trim()) risks.push('负责人将被清空，该条会标记为「负责人未明确」')
  if (item.due && !edit.due.trim()) risks.push('截止时间将被清空，该条会标记为「截止时间未明确」')
  if (item.note && !edit.note.trim()) risks.push('备注将被清空')
  const trimmed = edit.text.trim()
  if (item.text.length >= 12 && trimmed.length < item.text.length * 0.6) {
    risks.push('内容减少超过四成，可能丢失有效信息')
  }
  return risks
})

/** 把原文切成「前 / 命中 / 后」三段；没有命中时整段返回 */
const segments = computed(() => {
  const raw = meeting.value?.transcript ?? ''
  const hit = activeEvidence.value
  if (!hit || hit.end <= hit.start) {
    return [{ text: raw, hit: false }]
  }
  return [
    { text: raw.slice(0, hit.start), hit: false },
    { text: raw.slice(hit.start, hit.end), hit: true },
    { text: raw.slice(hit.end), hit: false },
  ]
})

function initial(name: string): string {
  return name.slice(0, 1)
}

function fieldClass(status: FieldStatus): string {
  if (status === '明确') return 'is-ok'
  if (status === '待确认') return 'is-wait'
  return 'is-missing'
}

function evidenceOf(item: MinuteItem): { start: number; end: number } | null {
  const evidence = item.evidence
  if (!evidence || evidence.start == null || evidence.end == null) return null
  return { start: evidence.start, end: evidence.end }
}

function isActive(item: MinuteItem): boolean {
  const hit = evidenceOf(item)
  if (!hit || !activeEvidence.value) return false
  return hit.start === activeEvidence.value.start && hit.end === activeEvidence.value.end
}

async function load(): Promise<void> {
  loading.value = true
  try {
    const [detail, minuteData] = await Promise.all([fetchMeeting(props.id), fetchMinutes(props.id)])
    meeting.value = detail
    minutes.value = minuteData
    error.value = ''
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    loading.value = false
  }
  void loadAudit()
  void loadBundle()
}

async function generate(force: boolean): Promise<void> {
  if (extracting.value) return
  if (force && hasMinutes.value) {
    const count =
      (minutes.value?.decisions.length ?? 0) +
      (minutes.value?.open_issues.length ?? 0) +
      (minutes.value?.action_items.length ?? 0)
    askConfirm({
      title: '重新生成将覆盖当前版本',
      desc:
        `当前为第 ${minutes.value?.revision_no} 版，共 ${count} 条，其中包含人工修改内容。` +
        '重新生成后，当前版本将由模型结果整体替换；旧内容仅可在变更记录中查询。是否继续？',
      okText: '覆盖并重新生成',
      danger: true,
      action: () => doGenerate(force),
    })
    return
  }
  await doGenerate(force)
}

async function doGenerate(force: boolean): Promise<void> {
  extracting.value = true
  error.value = ''
  notice.value = ''
  undoState.value = null
  try {
    const result = await extractMinutes(props.id, force)
    minutes.value = result
    if (meeting.value) {
      meeting.value.items_count =
        result.decisions.length + result.open_issues.length + result.action_items.length
      meeting.value.has_minutes = result.extract_status !== 'none'
    }
    notice.value =
      `纪要已生成：${result.decisions.length} 条决议、${result.open_issues.length} 条待确认议题、` +
      `${result.action_items.length} 项行动项。`
    activeEvidence.value = null
    void loadAudit()
    // 重新生成后旧提案要么被标失效，要么已经不能写入；侧栏必须同步刷新
    void loadBundle()
  } catch (err) {
    // 现场最容易被问到的分支：模型超时、JSON 不合法、网关限流都收敛到这一条提示
    error.value = `生成失败：${(err as Error).message}。请刷新后重试，避免连续点击。`
  } finally {
    extracting.value = false
  }
}

async function selectItem(item: MinuteItem): Promise<void> {
  const target = evidenceOf(item)
  if (!target) {
    activeEvidence.value = null
    return
  }
  activeEvidence.value = target
  await nextTick()
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  markRef.value?.scrollIntoView({
    block: 'center',
    behavior: reduceMotion ? 'auto' : 'smooth',
  })
}

async function onToggle(item: MinuteItem): Promise<void> {
  if (pending.value.has(item.id)) return
  const next = new Set(pending.value)
  next.add(item.id)
  pending.value = next
  actionError.value = ''
  const before = item.done
  item.done = !before
  try {
    const updated = await toggleAction(
      props.id,
      item.id,
      !before,
      minutes.value?.revision_no,
    )
    item.done = updated.done
  } catch (err) {
    item.done = before
    actionError.value = `没勾上：${(err as Error).message}`
  } finally {
    const rest = new Set(pending.value)
    rest.delete(item.id)
    pending.value = rest
  }
}

function openEdit(item: MinuteItem): void {
  edit.item = item
  edit.text = item.text
  edit.owner = item.owner
  edit.due = item.due
  edit.note = item.note
  edit.original = { text: item.text, owner: item.owner, due: item.due, note: item.note }
  edit.error = ''
  edit.open = true
}

function closeEdit(force = false): void {
  if (edit.saving) return
  if (!force && editDirty.value) {
    askConfirm({
      title: '修改尚未保存',
      desc: '关闭后本次修改将丢失。如需保留，请先点击「保存」。',
      okText: '放弃修改并关闭',
      danger: true,
      action: async () => closeEdit(true),
    })
    return
  }
  edit.open = false
  edit.item = null
  edit.original = { text: '', owner: '', due: '', note: '' }
}

async function saveEdit(): Promise<void> {
  if (!edit.item || edit.saving) return
  if (!edit.text.trim()) {
    edit.error = '条目内容不能为空。如不需保留该条，请直接删除。'
    return
  }
  if (editRisks.value.length) {
    askConfirm({
      title: '保存后将清空以下字段',
      desc: `${editRisks.value.join('；')}。旧值仍可在变更记录中查询，页面将显示「未提及」。`,
      okText: '确认保存',
      danger: true,
      action: doSave,
    })
    return
  }
  await doSave()
}

async function doSave(): Promise<void> {
  if (!edit.item || edit.saving) return
  edit.saving = true
  edit.error = ''
  try {
    const result = await patchItem(props.id, edit.item.id, {
      text: edit.text.trim(),
      owner: edit.owner.trim(),
      due: edit.due.trim(),
      note: edit.note.trim(),
      revision_no: minutes.value?.revision_no ?? undefined,
    })
    minutes.value = result
    const matched = [...result.decisions, ...result.open_issues, ...result.action_items].find(
      (item) => item.id === edit.item?.id,
    )
    if (matched) void selectItem(matched)
    notice.value = '已保存，变更已记录，版本号已更新。'
    edit.open = false
    edit.item = null
    void loadAudit()
  } catch (err) {
    // 40901 = 版本冲突：别处重新生成过，必须让用户重载后再改
    edit.error = (err as Error).message
  } finally {
    edit.saving = false
  }
}

function requestDelete(): void {
  const item = edit.item
  if (!item) return
  askConfirm({
    title: '确认删除该条目？',
    desc:
      '删除后立即生效，版本号同步更新。条目内容及原文依据将记入变更记录，' +
      '如需恢复，可点击页面顶部的「撤销删除」。',
    okText: '确认删除',
    danger: true,
    action: () => doDelete(item),
  })
}

async function doDelete(item: MinuteItem): Promise<void> {
  edit.saving = true
  edit.error = ''
  try {
    const result = await deleteItem(props.id, item.id, minutes.value?.revision_no ?? undefined)
    minutes.value = result
    edit.open = false
    edit.item = null
    activeEvidence.value = null
    undoState.value = { id: item.id, text: item.text }
    notice.value = `已删除 ${item.id}，变更记录已保留。`
    void loadAudit()
  } catch (err) {
    const message = (err as Error).message
    edit.error = message
    error.value = `删除失败：${message}`
  } finally {
    edit.saving = false
  }
}

async function undoDelete(): Promise<void> {
  const target = undoState.value
  if (!target) return
  try {
    const result = await undoDeleteItem(props.id, target.id)
    minutes.value = result
    undoState.value = null
    notice.value = `${target.id} 已恢复`
    void loadAudit()
  } catch (err) {
    undoState.value = null
    error.value = `恢复失败：${(err as Error).message}`
  }
}

function openSummaryEdit(): void {
  summaryEdit.value = minutes.value?.summary ?? ''
  summaryEdit.original = summaryEdit.value
  summaryEdit.error = ''
  summaryEdit.open = true
}

function closeSummaryEdit(force = false): void {
  if (summaryEdit.saving) return
  if (!force && summaryDirty.value) {
    askConfirm({
      title: '摘要修改尚未保存',
      desc: '关闭后本次修改将丢失。如需保留，请先点击「保存」。',
      okText: '放弃修改',
      danger: true,
      action: async () => closeSummaryEdit(true),
    })
    return
  }
  summaryEdit.open = false
}

async function saveSummary(): Promise<void> {
  if (summaryEdit.saving) return
  const next = summaryEdit.value.trim()
  if (!next) {
    summaryEdit.error = '摘要不能为空。如本次会议无明确结论，可填写「本次会议未形成摘要」。'
    return
  }
  const before = minutes.value?.summary ?? ''
  if (before.length >= 30 && next.length < before.length * 0.6) {
    askConfirm({
      title: '摘要长度明显缩短',
      desc: `原摘要 ${before.length} 字，当前 ${next.length} 字，可能遗漏背景信息。旧版本可在变更记录中查询。`,
      okText: '确认保存',
      danger: true,
      action: doSaveSummary,
    })
    return
  }
  await doSaveSummary()
}

async function doSaveSummary(): Promise<void> {
  if (summaryEdit.saving) return
  summaryEdit.saving = true
  summaryEdit.error = ''
  try {
    const result = await patchSummary(
      props.id,
      summaryEdit.value.trim(),
      minutes.value?.revision_no ?? undefined,
    )
    minutes.value = result
    summaryEdit.open = false
    notice.value = '摘要已保存，变更已记录，版本号已更新。'
    void loadAudit()
  } catch (err) {
    summaryEdit.error = (err as Error).message
  } finally {
    summaryEdit.saving = false
  }
}

function requestPromote(item: MinuteItem): void {
  askConfirm({
    title: '确认将该议题转为决议？',
    desc:
      `「${item.text}」将从「待确认议题」移入「会议决议」，编号随之重排。` +
      '变更记录将标注为人工确认；如误操作，可重新生成恢复。',
    okText: '确认转为决议',
    action: () => doPromote(item),
  })
}

async function doPromote(item: MinuteItem): Promise<void> {
  try {
    const result = await promoteIssue(props.id, item.id, minutes.value?.revision_no)
    minutes.value = result
    activeEvidence.value = null
    notice.value = `已转为决议：${item.text}`
    void loadAudit()
  } catch (err) {
    error.value = `转换失败：${(err as Error).message}`
  }
}

async function download(format: 'markdown' | 'json' | 'docx' | 'xlsx'): Promise<void> {
  try {
    const result = await exportMinutes(props.id, format)
    let body: BlobPart = result.content
    if (result.encoding === 'base64') {
      const binary = atob(result.content)
      const bytes = new Uint8Array(binary.length)
      for (let index = 0; index < binary.length; index += 1) {
        bytes[index] = binary.charCodeAt(index)
      }
      body = bytes
    }
    const blob = new Blob([body], { type: result.content_type })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = result.filename
    anchor.click()
    URL.revokeObjectURL(url)
    notice.value = `已下载：${result.filename}`
  } catch (err) {
    error.value = `导出失败：${(err as Error).message}`
  }
}

function warnUnsaved(event: BeforeUnloadEvent): void {
  if (!hasUnsaved.value) return
  event.preventDefault()
  event.returnValue = ''
}

onBeforeRouteLeave(() => {
  if (!hasUnsaved.value) return true
  return window.confirm('尚有修改未保存，离开后将丢失。是否继续离开？')
})

onMounted(() => {
  window.addEventListener('beforeunload', warnUnsaved)
  void load()
})

onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', warnUnsaved)
})
</script>

<template>
  <main id="main" class="page detail-page" tabindex="-1">
    <header class="band page-band">
      <ContourPlot :lines="26" />
      <RouterLink to="/meetings" class="back-link">← 返回会议库</RouterLink>

      <div v-if="meeting" class="detail-head">
        <p class="eyebrow">{{ meeting.topic }} · {{ meeting.date }}</p>
        <h1 class="page-title">{{ meeting.title }}</h1>
        <div class="detail-meta">
          <span class="status" :data-status="meeting.status">
            <i></i>{{ statusText[meeting.status] }}
          </span>
          <span>{{ meeting.start_time }} 开始 · {{ displayDuration }} 分钟</span>
          <span>{{ meeting.location }}</span>
          <span>{{ meeting.char_count }} 字原文</span>
        </div>
      </div>

      <div class="head-actions">
        <button
          type="button"
          class="btn btn-primary"
          :disabled="extracting"
          @click="generate(hasMinutes)"
        >
          {{ extracting ? '正在生成…' : hasMinutes ? '重新生成' : '生成会议纪要' }}
        </button>
        <button
          type="button"
          class="btn btn-ghost"
          :disabled="!hasMinutes"
          @click="download('docx')"
        >
          导出 Word
        </button>
        <button
          type="button"
          class="btn btn-ghost"
          :disabled="!hasMinutes"
          @click="download('xlsx')"
        >
          导出 Excel
        </button>
        <button
          type="button"
          class="btn btn-ghost"
          :disabled="!hasMinutes"
          @click="download('markdown')"
        >
          导出 Markdown
        </button>
        <button
          type="button"
          class="btn btn-ghost"
          :disabled="!hasMinutes"
          @click="download('json')"
        >
          导出 JSON
        </button>
      </div>
    </header>

    <AppAlert
      v-if="notice"
      type="success"
      :closable="true"
      show-icon
      :title="notice"
      class="page-notice"
      @close="notice = ''"
    />

    <div v-if="undoState" class="undo-bar">
      <span>已删除条目：「{{ undoState.text }}」</span>
      <button type="button" class="link-btn" @click="undoDelete">撤销删除</button>
    </div>

    <AppAlert
      v-if="error"
      type="error"
      :closable="false"
      show-icon
      :title="error"
      description="模型处理可能需要数分钟。如等待较久，请刷新页面查看结果；请勿连续点击，以免重复生成。"
      class="page-error"
    />

    <AppAlert
      v-if="meeting?.audio && meeting.transcript_status !== 'confirmed'"
      type="warning"
      :closable="false"
      show-icon
      :title="`录音转写尚未确认（当前状态：${transcriptText[meeting.transcript_status ?? 'draft']}），暂不可生成纪要`"
      description="机器转写可能存在错字。请对照录音完成校对并确认文字，再生成会议纪要。"
      class="page-warning"
    >
      <RouterLink :to="`/meetings/${props.id}/transcript`" class="link-btn">去校对</RouterLink>
    </AppAlert>

    <AppAlert
      v-for="warning in minutes?.warnings ?? []"
      :key="warning"
      type="warning"
      :closable="false"
      show-icon
      :title="warning"
      class="page-warning"
    />

    <AppSkeleton v-if="loading" :rows="8" animated class="page-skeleton" />

    <div v-else-if="meeting" class="detail-grid">
      <section class="card minutes-card">
        <div class="card-head">
          <h2>会议纪要</h2>
          <span class="card-note">
            <template v-if="hasMinutes">
              第 {{ minutes?.revision_no }} 版 · 更新于 {{ minutes?.updated_at }}
            </template>
            <template v-else>未生成</template>
          </span>
        </div>

        <div v-if="!hasMinutes" class="empty-gen">
          <p class="empty-title">尚未生成会议纪要</p>
          <p class="empty-desc">
            原文已保存，共 {{ meeting.char_count }} 字。点击上方「生成会议纪要」，系统将提取
            会议决议、待确认议题与行动项，并标注对应原文依据；无法定位的内容会单独标记。
          </p>
        </div>

        <template v-else>
          <div v-if="minutes?.summary" class="summary-block">
            <p class="minutes-summary">{{ minutes.summary }}</p>
            <button type="button" class="link-btn summary-edit" @click="openSummaryEdit">
              编辑摘要
            </button>
          </div>
          <p v-else-if="isEmptyResult" class="side-empty">
            未识别到会议决议、待确认议题或行动项，请结合原文复核。
          </p>

          <!-- 质量体检：先给结论，再逐条展开 -->
          <div v-if="quality" class="quality-bar">
            <span class="quality-chip" :data-tone="quality.unresolved ? 'warn' : 'ok'">
              原文可溯源 {{ quality.traced }} / {{ quality.total }}
            </span>
            <span
              class="quality-chip"
              :data-tone="quality.missingOwner + quality.pendingOwner ? 'warn' : 'ok'"
            >
              负责人未明确 {{ quality.missingOwner + quality.pendingOwner }}
            </span>
            <span
              class="quality-chip"
              :data-tone="quality.missingDue + quality.pendingDue ? 'warn' : 'ok'"
            >
              截止时间未明确 {{ quality.missingDue + quality.pendingDue }}
            </span>
            <span class="quality-chip" data-tone="ok">已完成 {{ doneCount }} / {{ quality.actions }}</span>
            <span class="quality-legend">
              字段状态
              <i class="legend-dot is-ok"></i>已明确
              <i class="legend-dot is-wait"></i>待确认
              <i class="legend-dot is-missing"></i>未提及
            </span>
          </div>

          <!-- 已确定结论 -->
          <div class="group">
            <div class="group-head">
              <h3>会议决议</h3>
              <span class="count">{{ minutes?.decisions.length ?? 0 }} 条</span>
            </div>
            <ul v-if="minutes?.decisions.length" class="item-list">
              <li
                v-for="(item, index) in minutes?.decisions"
                :key="item.id"
                class="item-card"
                :class="{ 'is-active': isActive(item) }"
                @click="selectItem(item)"
              >
                <div class="item-main">
                  <span class="item-id">决议 {{ String(index + 1).padStart(2, '0') }}</span>
                  <p class="item-text">{{ item.text }}</p>
                </div>
                <div class="item-foot">
                  <button
                    type="button"
                    class="evidence-chip"
                    :data-trace="item.evidence.status"
                    @click.stop="selectItem(item)"
                  >
                    <span class="trace-dot"></span>
                    {{ traceText[item.evidence.status] }}
                  </button>
                  <span v-if="item.evidence.quote" class="quote-preview">“{{ item.evidence.quote }}”</span>
                  <button type="button" class="link-btn" @click.stop="openEdit(item)">编辑</button>
                </div>
                <p v-if="item.note" class="item-note">{{ item.note }}</p>
              </li>
            </ul>
            <p v-else class="side-empty">本次会议未形成明确决议。</p>
          </div>

          <!-- 待确认议题 -->
          <div class="group">
            <div class="group-head">
              <h3>待确认议题</h3>
              <span class="count">{{ minutes?.open_issues.length ?? 0 }} 条</span>
            </div>
            <ul v-if="minutes?.open_issues.length" class="item-list">
              <li
                v-for="(item, index) in minutes?.open_issues"
                :key="item.id"
                class="item-card is-issue"
                :class="{ 'is-active': isActive(item) }"
                @click="selectItem(item)"
              >
                <div class="item-main">
                  <span class="item-id">议题 {{ String(index + 1).padStart(2, '0') }}</span>
                  <p class="item-text">{{ item.text }}</p>
                </div>
                <div class="item-foot">
                  <button
                    type="button"
                    class="evidence-chip"
                    :data-trace="item.evidence.status"
                    @click.stop="selectItem(item)"
                  >
                    <span class="trace-dot"></span>
                    {{ traceText[item.evidence.status] }}
                  </button>
                  <span v-if="item.evidence.quote" class="quote-preview">“{{ item.evidence.quote }}”</span>
                  <button type="button" class="link-btn" @click.stop="openEdit(item)">编辑</button>
                  <button type="button" class="link-btn" @click.stop="requestPromote(item)">
                    设为决议
                  </button>
                </div>
                <p v-if="item.note" class="item-note">{{ item.note }}</p>
              </li>
            </ul>
            <p v-else class="side-empty">无待确认议题。</p>
          </div>

          <!-- 行动项 -->
          <div class="group">
            <div class="group-head">
              <h3>行动项</h3>
              <span class="count">已完成 {{ doneCount }} / {{ minutes?.action_items.length ?? 0 }}</span>
            </div>
            <ul v-if="minutes?.action_items.length" class="item-list">
              <li
                v-for="item in minutes?.action_items"
                :key="item.id"
                class="item-card is-action"
                :class="{
                  'is-active': isActive(item),
                  'needs-attention': item.owner_status !== '明确' || item.due_status !== '明确',
                }"
                @click="selectItem(item)"
              >
                <div class="item-main">
                  <button
                    type="button"
                    class="check"
                    :aria-pressed="item.done"
                    :aria-label="`将「${item.text}」标记为${item.done ? '未完成' : '已完成'}`"
                    :disabled="pending.has(item.id)"
                    @click.stop="onToggle(item)"
                  >
                    <svg v-if="item.done" viewBox="0 0 16 16" aria-hidden="true">
                      <path d="M2.5 8.5 6 12 13.5 4" fill="none" stroke="currentColor" stroke-width="2" />
                    </svg>
                  </button>
                  <p class="item-text" :class="{ 'is-done': item.done }">{{ item.text }}</p>
                </div>
                <div class="action-meta">
                  <span class="field-badge" :class="fieldClass(item.owner_status)">
                    负责人：{{ item.owner || item.owner_status }}
                  </span>
                  <span class="field-badge" :class="fieldClass(item.due_status)">
                    截止：{{ item.due || item.due_status }}
                    <template v-if="item.due_estimated && item.due_date">（推算 {{ item.due_date }}）</template>
                  </span>
                  <span
                    class="field-badge"
                    :class="item.confidence >= 0.75 ? 'is-ok' : item.confidence >= 0.5 ? 'is-wait' : 'is-missing'"
                    title="由原文溯源强度与负责人/截止完整度派生"
                  >
                    置信 {{ Math.round(item.confidence * 100) }}%
                  </span>
                  <span class="field-badge" :class="item.review_status === 'reviewed' ? 'is-ok' : 'is-wait'">
                    {{ item.review_status === 'reviewed' ? '已核对' : '未核对' }}
                  </span>
                </div>
                <div class="item-foot">
                  <button
                    type="button"
                    class="evidence-chip"
                    :data-trace="item.evidence.status"
                    @click.stop="selectItem(item)"
                  >
                    <span class="trace-dot"></span>
                    {{ traceText[item.evidence.status] }}
                  </button>
                  <span v-if="item.evidence.quote" class="quote-preview">“{{ item.evidence.quote }}”</span>
                  <button type="button" class="link-btn" @click.stop="openEdit(item)">编辑</button>
                </div>
                <p v-if="item.note" class="item-note">{{ item.note }}</p>
              </li>
            </ul>
            <p v-else class="side-empty">本次会议未形成行动项。</p>
          </div>
        </template>

        <p v-if="actionError" class="todo-error">{{ actionError }}</p>
      </section>

      <aside class="detail-side" :class="{ 'is-pinned': pinnedSide }">
        <section class="card side-card orig-card">
          <div class="card-head">
            <h2>会议原文</h2>
            <span class="card-note">{{ activeEvidence ? '已定位到对应原句' : '点击条目 → 原文高亮' }}</span>
            <button
              type="button"
              class="pin-toggle"
              :aria-pressed="pinnedSide"
              :title="pinnedSide ? '改为随页面滚动' : '固定在右侧，滚动时不动'"
              @click="togglePinned"
            >
              {{ pinnedSide ? '跟随滚动' : '固定显示' }}
            </button>
          </div>
          <p v-if="!activeEvidence" class="orig-guide">
            点击左侧「会议决议 / 待确认议题 / 行动项」中的任一条，右侧原文会高亮对应原句。
          </p>
          <p class="orig-text">
            <template v-for="(segment, index) in segments" :key="index">
              <mark v-if="segment.hit" ref="markRef" class="orig-hit">{{ segment.text }}</mark>
              <span v-else>{{ segment.text }}</span>
            </template>
          </p>
          <p v-if="activeEvidence" class="orig-foot">
            <button type="button" class="link-btn" @click="activeEvidence = null">取消定位</button>
          </p>
        </section>

        <section class="card side-card">
          <div class="card-head"><h2>会议信息</h2></div>
          <dl class="info-rows">
            <div><dt>日期</dt><dd>{{ meeting.date }} {{ meeting.start_time }}</dd></div>
            <div><dt>时长</dt><dd>{{ displayDuration }} 分钟</dd></div>
            <div><dt>地点</dt><dd>{{ meeting.location }}</dd></div>
            <div><dt>主题</dt><dd>{{ meeting.topic }}</dd></div>
            <div><dt>状态</dt><dd>{{ statusText[meeting.status] }} · {{ extractText[meeting.extract_status] }}</dd></div>
            <div><dt>源文件</dt><dd class="mono">{{ meeting.doc_name }}</dd></div>
          </dl>
        </section>

        <section class="card side-card">
          <div class="card-head">
            <h2>项目与录音</h2>
          </div>

          <div v-if="meeting.audio" class="audio-brief">
            <p class="audio-name">{{ meeting.audio.filename }} · {{ meeting.audio.duration_sec.toFixed(1) }} 秒</p>
            <p class="audio-state" :data-state="meeting.transcript_status">
              {{ transcriptText[meeting.transcript_status ?? 'draft'] }}
            </p>
            <RouterLink :to="`/meetings/${props.id}/transcript`" class="link-btn">
              {{ meeting.transcript_status === 'confirmed' ? '查看录音与转写' : '校对文字' }}
            </RouterLink>
          </div>
          <p v-else class="side-empty">本场会议为手动录入，无录音文件。</p>

          <div class="bundle-projects">
            <span v-if="bundle?.projects.length" class="fact-label">关联项目</span>
            <ul v-if="bundle?.projects.length" class="bundle-links">
              <li v-for="item in bundle?.projects" :key="item.id">
                <RouterLink :to="`/projects/${item.id}`">{{ item.name }}</RouterLink>
              </li>
            </ul>
            <p v-else class="side-empty">尚未关联项目。</p>
          </div>

          <div class="bundle-actions">
            <button type="button" class="btn btn-ghost btn-sm" :disabled="analyzing || !hasMinutes" @click="analyzeProjects">
              {{ analyzing ? '正在提取…' : '提取项目更新建议' }}
            </button>
            <span v-if="bundle?.proposals.length" class="bundle-count">
              {{ bundle.proposals.filter((item) => item.status === 'pending').length }} 条待确认
            </span>
          </div>
          <p v-if="projectNotice" class="bundle-notice">{{ projectNotice }}</p>
        </section>

        <!-- 本次会议的待写入：确认一条才写一条 -->
        <section v-if="bundle?.proposals.length" class="card side-card">
          <div class="card-head">
            <h2>项目更新建议</h2>
            <span class="card-note">展开可查看原文依据</span>
          </div>
          <p class="pending-hint">
            请逐条审核，确认后写入，不采纳则保留记录。如出现「新项目」，需先确认项目归属，
            相关任务才能写入。
          </p>
          <ul class="mini-proposals">
            <li v-for="proposal in bundle.proposals" :key="proposal.id" :data-status="proposal.status">
              <div class="mini-head">
                <span class="proposal-kind" :data-kind="proposal.kind">{{ proposalKindText(proposal.kind) }}</span>
                <span class="proposal-meeting">{{ proposal.project_name || '归属待定' }}</span>
                <span class="mini-status">{{ proposalMiniStatus(proposal) }}</span>
              </div>
              <p class="proposal-value"><b>{{ proposal.label }}</b><span>{{ proposal.value }}</span></p>
              <p v-if="proposal.old_value" class="proposal-old">原值：{{ proposal.old_value }}</p>
              <p v-if="proposal.evidence_quote" class="proposal-quote">“{{ proposal.evidence_quote }}”</p>
              <div v-if="proposal.status === 'pending' && !proposal.stale" class="proposal-actions">
                <button type="button" class="link-btn" :disabled="projectBusy === proposal.id" @click="acceptProjectProposal(proposal)">
                  写入
                </button>
                <button type="button" class="link-btn" :disabled="projectBusy === proposal.id" @click="rejectProjectProposal(proposal)">
                  不写入
                </button>
              </div>
            </li>
          </ul>
        </section>

        <section class="card side-card">
          <div class="card-head">
            <h2>参会人员</h2>
            <span class="card-note">{{ meeting.participants.length }} 人</span>
          </div>
          <ul v-if="meeting.participants.length" class="people">
            <li v-for="person in meeting.participants" :key="person.name">
              <span class="avatar" aria-hidden="true">{{ initial(person.name) }}</span>
              <div>
                <b>{{ person.name }}</b>
                <small>{{ person.role }}</small>
              </div>
            </li>
          </ul>
          <p v-else class="side-empty">创建会议时未填写参会人员。</p>
        </section>

        <section class="card side-card audit-card">
          <div class="card-head">
            <h2>变更记录</h2>
            <span class="card-note">{{ audit.length }} 条 · 最近的在前</span>
          </div>
          <ul v-if="audit.length" class="audit-list">
            <li v-for="entry in audit.slice(0, 10)" :key="entry.id">
              <span class="audit-time">{{ entry.created_at.slice(5, 16) }}</span>
              <span class="audit-action" :data-action="entry.action">{{ auditLabel(entry) }}</span>
              <span v-if="entry.item_id" class="audit-item">{{ entry.item_id }}</span>
            </li>
          </ul>
          <p v-else class="side-empty">暂无变更记录。生成纪要或人工修改后，将在此留痕。</p>
        </section>
      </aside>
    </div>

    <!-- 编辑条目：原生模态，避免再引入 Element 组件 -->
    <div v-if="edit.open" class="modal-mask" @click.self="closeEdit()">
      <div class="modal" role="dialog" aria-modal="true" aria-label="改条目">
        <div class="modal-head">
          <h2>编辑条目</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="closeEdit()">×</button>
        </div>
        <p class="modal-hint">
          保存后将记入变更记录，版本号同步更新（当前为第 {{ minutes?.revision_no }} 版）。
          负责人、截止时间留空表示原文未提及，系统不会自动补全。
        </p>

        <label class="field-label" for="edit-text">条目内容</label>
        <textarea id="edit-text" v-model="edit.text" class="textarea" rows="4" />

        <div class="modal-row">
          <div>
            <label class="field-label" for="edit-owner">负责人</label>
            <input id="edit-owner" v-model="edit.owner" class="input" type="text" placeholder="原文未提及则留空" />
          </div>
          <div>
            <label class="field-label" for="edit-due">截止时间</label>
            <input id="edit-due" v-model="edit.due" class="input" type="text" placeholder="按原文填写，如 下周三" />
          </div>
        </div>

        <label class="field-label" for="edit-note">备注</label>
        <input id="edit-note" v-model="edit.note" class="input" type="text" placeholder="选填" />

        <p v-if="editRisks.length" class="risk-hint">
          保存前需再次确认：
          <span v-for="risk in editRisks" :key="risk">· {{ risk }}</span>
        </p>

        <p v-if="edit.error" class="form-error">{{ edit.error }}</p>

        <div class="modal-actions">
          <button
            type="button"
            class="btn btn-ghost btn-danger-ghost"
            :disabled="edit.saving"
            @click="requestDelete"
          >
            删除条目
          </button>
          <span v-if="editDirty" class="dirty-tag">未保存</span>
          <span class="modal-spacer"></span>
          <button type="button" class="btn btn-ghost" :disabled="edit.saving" @click="closeEdit()">取消</button>
          <button type="button" class="btn btn-primary" :disabled="edit.saving" @click="saveEdit">
            {{ edit.saving ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 摘要改写 -->
    <div v-if="summaryEdit.open" class="modal-mask" @click.self="closeSummaryEdit()">
      <div class="modal" role="dialog" aria-modal="true" aria-label="改摘要">
        <div class="modal-head">
          <h2>编辑摘要</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="closeSummaryEdit()">×</button>
        </div>
        <p class="modal-hint">
          摘要由模型概括生成。保存后将记入变更记录，版本号同步更新（当前为第 {{ minutes?.revision_no }} 版）。
          摘要不能为空；如内容明显缩短，保存前需再次确认。
        </p>
        <textarea v-model="summaryEdit.value" class="textarea" rows="6" maxlength="2000" />
        <p class="modal-count">{{ summaryEdit.value.trim().length }} / 2000 字</p>
        <p v-if="summaryEdit.error" class="form-error">{{ summaryEdit.error }}</p>
        <div class="modal-actions">
          <span v-if="summaryDirty" class="dirty-tag">未保存</span>
          <span class="modal-spacer"></span>
          <button type="button" class="btn btn-ghost" :disabled="summaryEdit.saving" @click="closeSummaryEdit()">
            取消
          </button>
          <button type="button" class="btn btn-primary" :disabled="summaryEdit.saving" @click="saveSummary">
            {{ summaryEdit.saving ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 归属待定的项目提案：不硬塞，人选一个 -->
    <div v-if="assign.open" class="modal-mask" @click.self="assign.open = false">
      <div class="modal" role="dialog" aria-modal="true" aria-label="指定项目归属">
        <div class="modal-head">
          <h2>指定项目归属</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="assign.open = false">×</button>
        </div>
        <p class="modal-hint">
          「{{ assign.proposal?.value }}」的归属尚未确定。请选择已有项目，或新建项目；暂不归属则不会写入。
        </p>
        <div class="assign-tabs">
          <button type="button" :class="{ 'is-active': assign.mode === 'existing' }" @click="assign.mode = 'existing'">
            已有项目
          </button>
          <button type="button" :class="{ 'is-active': assign.mode === 'new' }" @click="assign.mode = 'new'">
            新建项目
          </button>
        </div>
        <select v-if="assign.mode === 'existing'" v-model="assign.projectId" class="input">
          <option v-for="item in bundle?.all_projects ?? []" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
        <input v-else v-model="assign.newName" class="input" type="text" placeholder="新项目名称" />
        <div class="modal-actions">
          <span class="modal-spacer"></span>
          <button type="button" class="btn btn-ghost" @click="assign.open = false">暂不归属</button>
          <button type="button" class="btn btn-primary" @click="confirmAssign">确认归属并写入</button>
        </div>
      </div>
    </div>

    <!-- 通用二次确认：删除 / 清空字段 / 覆盖式重新生成 -->
    <div v-if="confirmBox.open" class="modal-mask" @click.self="confirmBox.open = false">
      <div class="modal modal-confirm" role="dialog" aria-modal="true" :aria-label="confirmBox.title">
        <div class="modal-head">
          <h2>{{ confirmBox.title }}</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="confirmBox.open = false">
            ×
          </button>
        </div>
        <p class="modal-hint">{{ confirmBox.desc }}</p>
        <div class="modal-actions">
          <span class="modal-spacer"></span>
          <button type="button" class="btn btn-ghost" @click="confirmBox.open = false">取消</button>
          <button
            type="button"
            class="btn"
            :class="confirmBox.danger ? 'btn-danger' : 'btn-primary'"
            @click="runConfirm"
          >
            {{ confirmBox.okText }}
          </button>
        </div>
      </div>
    </div>
  </main>
</template>
