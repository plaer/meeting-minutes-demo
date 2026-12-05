<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { acceptProposal, fetchProject, fetchProjects, rejectProposal } from '../api/projects'
import ContourPlot from '../components/ContourPlot.vue'
import type { ProjectDetail, ProjectFact, ProjectProposal, ProjectSummary } from '../types'

const props = defineProps<{ id: string }>()

const project = ref<ProjectDetail | null>(null)
const allProjects = ref<ProjectSummary[]>([])
const loading = ref(true)
const error = ref('')
const notice = ref('')
const busy = ref<number | null>(null)

/** 写入前人工调整：改内容、改归属，来源会议和原文依据不变 */
const adjust = reactive({
  open: false,
  proposal: null as ProjectProposal | null,
  value: '',
  target: '',
  newName: '',
  error: '',
})

const currentFacts = computed(() =>
  (project.value?.facts ?? []).filter((fact) => fact.status !== 'superseded'),
)
const historyFacts = computed(() =>
  (project.value?.facts ?? []).filter((fact) => fact.status === 'superseded'),
)

const grouped = computed(() => {
  const groups = new Map<string, ProjectFact[]>()
  for (const fact of currentFacts.value) {
    const key = fact.category || '其他'
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key)?.push(fact)
  }
  return [...groups.entries()]
})

const changeText: Record<string, string> = {
  fact_update: '改了个说法',
  task_add: '多了个任务',
  conflict: '两场会说法不一样',
  project_create: '项目立起来了',
}

function factTone(status: string): string {
  if (status === 'conflict') return 'conflict'
  if (status === 'superseded') return 'history'
  return 'active'
}

function proposalKindText(kind: string): string {
  return (
    {
      fact: '补一条情况',
      task: '加一个任务',
      new_project: '像是该单开个项目',
      conflict: '跟现有的说法打架',
      unresolved: '不知道该归哪',
    }[kind] ?? kind
  )
}

async function load(): Promise<void> {
  loading.value = true
  try {
    const [detail, projects] = await Promise.all([fetchProject(props.id), fetchProjects()])
    project.value = detail
    allProjects.value = projects
    error.value = ''
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    loading.value = false
  }
}

async function accept(proposal: ProjectProposal): Promise<void> {
  if (proposal.kind === 'unresolved' || (!proposal.project_id && proposal.kind === 'fact')) {
    openAdjust(proposal)
    return
  }
  await doAccept(proposal, {})
}

function openAdjust(proposal: ProjectProposal): void {
  adjust.proposal = proposal
  adjust.value = proposal.value
  adjust.target = proposal.project_id || '__new__'
  adjust.newName = proposal.kind === 'new_project' ? proposal.project_name || proposal.label : ''
  adjust.error = ''
  adjust.open = true
}

async function confirmAdjust(): Promise<void> {
  const proposal = adjust.proposal
  if (!proposal) return
  const value = adjust.value.trim()
  if (!value) {
    adjust.error = '内容别空着。不想写，就点「这条不写」。'
    return
  }
  if (proposal.kind === 'new_project') {
    const name = adjust.newName.trim()
    if (!name) {
      adjust.error = '新项目还没名字。'
      return
    }
    adjust.open = false
    await doAccept(proposal, {
      new_project_name: name,
      ...(value !== proposal.value ? { value } : {}),
    })
    return
  }
  if (adjust.target === '__new__') {
    const name = adjust.newName.trim()
    if (!name) {
      adjust.error = '新项目还没名字。'
      return
    }
    adjust.open = false
    await doAccept(proposal, {
      new_project_name: name,
      ...(value !== proposal.value ? { value } : {}),
    })
    return
  }
  if (!adjust.target) {
    adjust.error = '还没选归哪个项目。'
    return
  }
  const decision: { project_id?: string; value?: string } = { project_id: adjust.target }
  if (value !== proposal.value) decision.value = value
  adjust.open = false
  await doAccept(proposal, decision)
}

async function doAccept(
  proposal: ProjectProposal,
  decision: { project_id?: string; new_project_name?: string; value?: string },
): Promise<void> {
  busy.value = proposal.id
  error.value = ''
  try {
    const result = await acceptProposal(proposal.id, decision)
    notice.value =
      result.written === 'exists'
        ? '该项目中已存在相同内容，未重复写入。'
        : `已写入：${proposal.label || proposal.value}`
    if (result.project && result.project.id !== props.id) {
      project.value = await fetchProject(result.project.id)
    } else {
      await load()
    }
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    busy.value = null
  }
}

async function reject(proposal: ProjectProposal): Promise<void> {
  busy.value = proposal.id
  try {
    await rejectProposal(proposal.id)
    notice.value = '已标记为不写入。提案仍保留在历史记录中，可随时查看。'
    await load()
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    busy.value = null
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <main id="main" class="page project-detail-page" tabindex="-1">
    <header class="band page-band">
      <ContourPlot :lines="24" />
      <RouterLink to="/projects" class="back-link">← 返回项目</RouterLink>
      <p class="eyebrow">跨会议积累</p>
      <h1 class="page-title">{{ project?.name ?? '项目' }}</h1>
      <p v-if="project" class="page-desc">{{ project.goal }}</p>
      <p v-if="project?.scope" class="page-scope">范围：{{ project.scope }}</p>
      <div v-if="project" class="detail-meta">
        <span>{{ project.meetings.length }} 场会议</span>
        <span>{{ currentFacts.length }} 条已确定事项</span>
        <span>{{ project.tasks.length }} 项待办任务</span>
        <span>{{ project.pending_proposals.length }} 条待确认更新</span>
      </div>
    </header>

    <AppAlert v-if="notice" type="success" :closable="true" show-icon :title="notice" class="page-notice" @close="notice = ''" />
    <AppAlert v-if="error" type="error" :closable="false" show-icon :title="error" class="page-error" />
    <AppSkeleton v-if="loading" :rows="8" animated class="page-skeleton" />

    <div v-else-if="project" class="project-layout">
      <section class="project-main">
        <!-- 待确认：模型提了什么、证据在哪、写入还是拒绝 -->
        <section v-if="project.pending_proposals.length" class="card pending-card">
          <div class="card-head">
            <h2>待确认更新</h2>
            <span class="card-note">{{ project.pending_proposals.length }} 条 · 由会议纪要提取</span>
          </div>
          <p class="pending-hint">
            以下内容由模型根据会议纪要提取，尚未写入项目。确认无误后可直接写入；如需调整，可编辑后写入；
            不需要的内容可标记为不写入。若提案建议新建项目，请先确认该提案，后续同一项目的任务才能正常归属。
          </p>
          <ul class="proposal-list">
            <li v-for="proposal in project.pending_proposals" :key="proposal.id" class="proposal">
              <div class="proposal-head">
                <span class="proposal-kind" :data-kind="proposal.kind">
                  {{ proposalKindText(proposal.kind) }}
                </span>
                <span class="proposal-meeting">{{ proposal.meeting_title }}</span>
                <span v-if="proposal.old_value" class="proposal-old">原：{{ proposal.old_value }}</span>
              </div>
              <p class="proposal-value">
                <b>{{ proposal.label }}</b>
                <span>{{ proposal.value }}</span>
              </p>
              <p v-if="proposal.evidence_quote" class="proposal-quote">“{{ proposal.evidence_quote }}”</p>
              <p v-if="proposal.note" class="proposal-note">{{ proposal.note }}</p>
              <div class="proposal-actions">
                <button type="button" class="btn btn-primary btn-sm" :disabled="busy === proposal.id" @click="accept(proposal)">
                  写入
                </button>
                <button type="button" class="btn btn-ghost btn-sm" :disabled="busy === proposal.id" @click="openAdjust(proposal)">
                  编辑后写入
                </button>
                <button type="button" class="btn btn-ghost btn-sm" :disabled="busy === proposal.id" @click="reject(proposal)">
                  不写入
                </button>
              </div>
            </li>
          </ul>
        </section>

        <!-- 当前情况：按类别分组，冲突两条并排 -->
        <section class="card">
          <div class="card-head">
            <h2>当前情况</h2>
            <span class="card-note">已确认事项；存在冲突的条目会并列显示</span>
          </div>
          <div v-for="[category, facts] in grouped" :key="category" class="fact-group">
            <h3>{{ category }}</h3>
            <ul class="fact-list">
              <li v-for="fact in facts" :key="fact.id" class="fact-row" :data-tone="factTone(fact.status)">
                <span class="fact-label">{{ fact.label }}</span>
                <span class="fact-value">{{ fact.value }}</span>
                <span class="fact-source">
                  <RouterLink
                    v-if="fact.source_meeting_id"
                    :to="`/meetings/${fact.source_meeting_id}`"
                    class="source-link"
                  >
                    {{ fact.source_meeting_title || fact.source_meeting_id }}
                  </RouterLink>
                  <template v-else>{{ fact.source_meeting_title || '来源未记录' }}</template>
                  <span v-if="fact.status === 'conflict'" class="conflict-tag">存在两种说法 · 均保留</span>
                </span>
                <q v-if="fact.evidence_quote" class="fact-quote">{{ fact.evidence_quote }}</q>
              </li>
            </ul>
          </div>
          <p v-if="!currentFacts.length" class="side-empty">暂无已确认事项。</p>

          <details v-if="historyFacts.length" class="history-facts">
            <summary>历史版本（{{ historyFacts.length }} 条）</summary>
            <ul>
              <li v-for="fact in historyFacts" :key="fact.id">
                <span>{{ fact.label }}：{{ fact.value }}</span>
                <small>{{ fact.source_meeting_title }}</small>
              </li>
            </ul>
          </details>
        </section>

        <!-- 任务 -->
        <section class="card">
          <div class="card-head">
            <h2>待办任务</h2>
            <span class="card-note">{{ project.tasks.filter((task) => !task.done).length }} 项未完成</span>
          </div>
          <ul v-if="project.tasks.length" class="task-list">
            <li v-for="task in project.tasks" :key="task.id" :class="{ 'is-done': task.done }">
              <span class="task-text">{{ task.text }}</span>
              <span class="task-meta">{{ task.owner || '负责人未明确' }} · {{ task.due || '截止时间未明确' }}</span>
              <span class="task-source">
                <RouterLink v-if="task.meeting_id" :to="`/meetings/${task.meeting_id}`" class="source-link">
                  {{ task.meeting_title }}
                </RouterLink>
                <template v-else>{{ task.meeting_title }}</template>
              </span>
              <q v-if="task.evidence_quote" class="fact-quote task-quote">{{ task.evidence_quote }}</q>
            </li>
          </ul>
          <p v-else class="side-empty">还没有关联任务。</p>
        </section>
      </section>

      <aside class="project-side">
        <!-- 发展过程：答辩时证明信息是怎么变的 -->
        <section class="card side-card">
          <div class="card-head">
            <h2>发展过程</h2>
            <span class="card-note">按时间倒序</span>
          </div>
          <ol v-if="project.changes.length" class="timeline">
            <li v-for="change in project.changes" :key="change.id">
              <span class="timeline-time">{{ change.created_at }}</span>
              <span class="timeline-kind" :data-kind="change.kind">
                {{ changeText[change.kind] ?? change.kind }}
              </span>
              <p class="timeline-label">{{ change.label }}</p>
              <p v-if="change.old_value" class="timeline-values">
                <span class="old">{{ change.old_value }}</span>
                <span class="arrow">→</span>
                <span class="new">{{ change.new_value }}</span>
              </p>
              <p v-else class="timeline-values"><span class="new">{{ change.new_value }}</span></p>
              <p class="timeline-source">{{ change.reason || '会议确认' }} · {{ change.meeting_title }}</p>
            </li>
          </ol>
          <p v-else class="side-empty">暂无变更记录。确认更新后，将在此记录原值、变更后值及来源会议。</p>
        </section>

        <section class="card side-card">
          <div class="card-head"><h2>关联会议</h2></div>
          <ul class="meeting-links">
            <li v-for="meeting in project.meetings" :key="meeting.id">
              <RouterLink :to="`/meetings/${meeting.id}`">{{ meeting.title }}</RouterLink>
              <small>
                {{ meeting.date }}
                <span v-if="meeting.pending_count" class="meeting-pending">还有 {{ meeting.pending_count }} 条待确认</span>
              </small>
            </li>
          </ul>
          <p v-if="!project.meetings.length" class="side-empty">还没有关联会议。</p>
        </section>
      </aside>
    </div>

    <!-- 写入前调整：内容、归属都可以改，来源会议和原文依据不变 -->
    <div v-if="adjust.open" class="modal-mask" @click.self="adjust.open = false">
      <div class="modal" role="dialog" aria-modal="true" aria-label="编辑项目更新">
        <div class="modal-head">
          <h2>编辑后写入</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="adjust.open = false">×</button>
        </div>
        <p class="modal-hint">
          写入前可修改内容与项目归属。写入后将保留原会议及原文依据，并在变更记录中标注「人工调整」。
        </p>

        <label class="field-label" for="adjust-value">写入内容</label>
        <textarea id="adjust-value" v-model="adjust.value" class="textarea" rows="4" maxlength="2000" />
        <p class="modal-count">{{ adjust.value.trim().length }} / 2000 字</p>
        <p v-if="adjust.proposal?.evidence_quote" class="proposal-quote">
          原文依据：“{{ adjust.proposal.evidence_quote }}”
        </p>

        <template v-if="adjust.proposal?.kind === 'new_project'">
          <label class="field-label" for="adjust-name">新项目名称</label>
          <input id="adjust-name" v-model="adjust.newName" class="input" type="text" maxlength="100" />
        </template>
        <template v-else>
          <label class="field-label" for="adjust-target">归属项目</label>
          <select id="adjust-target" v-model="adjust.target" class="input">
            <option v-for="item in allProjects" :key="item.id" :value="item.id">
              {{ item.name }}{{ item.id === adjust.proposal?.project_id ? '（当前归属）' : '' }}
            </option>
            <option value="__new__">新建项目</option>
          </select>
          <input
            v-if="adjust.target === '__new__'"
            v-model="adjust.newName"
            class="input adjust-name"
            type="text"
            maxlength="100"
            placeholder="请输入新项目名称"
          />
        </template>

        <p v-if="adjust.error" class="form-error">{{ adjust.error }}</p>
        <div class="modal-actions">
          <span class="modal-spacer"></span>
          <button type="button" class="btn btn-ghost" @click="adjust.open = false">取消</button>
          <button type="button" class="btn btn-primary" :disabled="busy === adjust.proposal?.id" @click="confirmAdjust">
            保存并写入
          </button>
        </div>
      </div>
    </div>
  </main>
</template>
