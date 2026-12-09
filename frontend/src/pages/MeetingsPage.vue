<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { isAbortError } from '../api/client'
import { deleteMeeting, fetchMeetings, restoreMeeting } from '../api/meetings'
import ContourPlot from '../components/ContourPlot.vue'
import type { MeetingListItem, MeetingStatus } from '../types'

const filters: { label: string; value: '' | MeetingStatus }[] = [
  { label: '全部', value: '' },
  { label: '已完成', value: 'completed' },
  { label: '生成中', value: 'processing' },
  { label: '未整理', value: 'draft' },
]

const statusText: Record<MeetingStatus, string> = {
  completed: '已完成',
  processing: '生成中',
  draft: '未整理',
}

const pageSize = 20

const keyword = ref('')
const status = ref<'' | MeetingStatus>('')
const items = ref<MeetingListItem[]>([])
const total = ref(0)
const loading = ref(false)
/** 已有内容时的重新查询：保留列表、轻微压暗，不再整块闪成骨架屏 */
const refreshing = ref(false)
const hasLoaded = ref(false)
const error = ref('')
/** 转写失败的占位会议默认隐藏，打开这个开关才查出来重试 */
const includeFailed = ref(false)
const failedCount = ref(0)
/** 当前已加载到第几页；筛选或关键词变化时回到第 1 页 */
const page = ref(1)
const loadingMore = ref(false)
const moreError = ref('')

const hasMore = computed(() => items.value.length < total.value)

let searchTimer: number | undefined
/** 搜索词变化时取消上一笔请求，慢网络下避免旧结果盖掉新结果 */
let controller: AbortController | undefined

const isEmpty = computed(
  () => !loading.value && !refreshing.value && !error.value && items.value.length === 0,
)

/** 删除会议：弹窗要手打标题才算数，服务端也会再校验一次 */
const deleting = ref<MeetingListItem | null>(null)
const deleteInput = ref('')
const deleteError = ref('')
const deleteBusy = ref(false)
/** 刚删掉的那场，用于列表顶部「撤销删除」 */
const undoMeeting = ref<{ id: string; title: string } | null>(null)

const deleteReady = computed(
  () => !!deleting.value && deleteInput.value.trim() === deleting.value.title.trim(),
)

function askDelete(meeting: MeetingListItem): void {
  deleting.value = meeting
  deleteInput.value = ''
  deleteError.value = ''
}

function closeDelete(): void {
  if (deleteBusy.value) return
  deleting.value = null
  deleteInput.value = ''
  deleteError.value = ''
}

async function doDelete(): Promise<void> {
  const target = deleting.value
  if (!target || !deleteReady.value || deleteBusy.value) return
  deleteBusy.value = true
  deleteError.value = ''
  try {
    await deleteMeeting(target.id, target.title)
    items.value = items.value.filter((item) => item.id !== target.id)
    total.value = Math.max(0, total.value - 1)
    undoMeeting.value = { id: target.id, title: target.title }
    deleting.value = null
  } catch (err) {
    deleteError.value = (err as Error).message
  } finally {
    deleteBusy.value = false
  }
}

async function undoMeetingDelete(): Promise<void> {
  const target = undoMeeting.value
  if (!target) return
  try {
    await restoreMeeting(target.id)
    undoMeeting.value = null
    await load()
  } catch (err) {
    deleteError.value = (err as Error).message
  }
}

function splitDate(value: string): { day: string; month: string; year: string } {
  const [year = '', month = '', day = ''] = value.split('-')
  return { day, month: month.replace(/^0/, ''), year }
}

async function load(reset = true): Promise<void> {
  controller?.abort()
  const current = new AbortController()
  controller = current

  if (reset) {
    page.value = 1
    moreError.value = ''
  }
  if (hasLoaded.value) refreshing.value = true
  else loading.value = true

  try {
    const data = await fetchMeetings(
      {
        keyword: keyword.value,
        status: status.value,
        page: page.value,
        page_size: pageSize,
        include_failed: includeFailed.value,
      },
      { signal: current.signal },
    )
    if (current.signal.aborted) return
    items.value = reset ? data.items : [...items.value, ...data.items]
    total.value = data.total
    failedCount.value = data.failed_count ?? 0
    error.value = ''
    hasLoaded.value = true
  } catch (err) {
    if (isAbortError(err) || current.signal.aborted) return
    error.value = (err as Error).message
  } finally {
    if (!current.signal.aborted) {
      loading.value = false
      refreshing.value = false
    }
  }
}

/** 追加下一页；失败保留已加载内容，只在按钮下方提示 */
async function loadMore(): Promise<void> {
  if (loadingMore.value || !hasMore.value) return
  loadingMore.value = true
  moreError.value = ''
  const next = page.value + 1
  try {
    const data = await fetchMeetings({
      keyword: keyword.value,
      status: status.value,
      page: next,
      page_size: pageSize,
      include_failed: includeFailed.value,
    })
    items.value = [...items.value, ...data.items]
    total.value = data.total
    page.value = next
  } catch (err) {
    if (isAbortError(err)) return
    moreError.value = (err as Error).message
  } finally {
    loadingMore.value = false
  }
}

watch([keyword, status, includeFailed], () => {
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    void load()
  }, 320)
})

onMounted(() => {
  void load()
})

onBeforeUnmount(() => {
  window.clearTimeout(searchTimer)
  controller?.abort()
})
</script>

<template>
  <main id="main" class="page" tabindex="-1">
    <header class="band page-band">
      <ContourPlot :lines="26" />
      <p class="eyebrow">Meetings</p>
      <h1 class="page-title">会议库</h1>
      <p class="page-desc">
        点开任意一场会议，查看结构化纪要，并逐条回溯到原话。
      </p>
    </header>

    <div class="toolbar">
      <label class="search">
        <input
          v-model="keyword"
          type="search"
          placeholder="按标题、主题或人名搜索"
          aria-label="搜索会议"
        />
        <span class="search-mark" aria-hidden="true">⌕</span>
      </label>

      <div class="filters" role="group" aria-label="按状态筛选">
        <button
          v-for="filter in filters"
          :key="filter.value"
          type="button"
          class="filter-pill"
          :class="{ 'is-on': status === filter.value }"
          @click="status = filter.value"
        >
          {{ filter.label }}
        </button>
      </div>

      <RouterLink to="/meetings/new" class="btn btn-primary btn-create">
        新建会议
        <span class="btn-arrow">+</span>
      </RouterLink>
    </div>

    <AppAlert
      v-if="error"
      type="error"
      :closable="false"
      show-icon
      :title="`会议列表加载失败：${error}`"
      description="请刷新页面重试；若仍失败，稍后再访问。"
      class="page-error"
    />

    <div v-if="undoMeeting" class="undo-bar">
      <span>「{{ undoMeeting.title }}」已移入删除范围，原文与纪要均保留，可随时恢复。</span>
      <button type="button" class="link-btn" @click="undoMeetingDelete">撤销删除</button>
    </div>

    <AppAlert
      v-if="deleteError"
      type="error"
      :closable="true"
      show-icon
      :title="`删除失败：${deleteError}`"
      class="page-error"
      @close="deleteError = ''"
    />

    <div v-if="failedCount" class="attention-bar">
      <span>
        有 {{ failedCount }} 场会议的录音未完成转写，已默认隐藏。原始录音与占位原文均保留，可点开重试。
      </span>
      <button type="button" class="link-btn" @click="includeFailed = !includeFailed">
        {{ includeFailed ? '隐藏这些会议' : '显示这些会议' }}
      </button>
    </div>

    <AppSkeleton v-else-if="loading" :rows="6" animated class="page-skeleton" />

    <div v-else class="meeting-list" :class="{ 'is-refreshing': refreshing }" :aria-busy="refreshing">
      <div v-for="meeting in items" :key="meeting.id" class="meeting-row-wrap">
        <RouterLink
          :to="meeting.audio_status === 'failed'
            ? `/meetings/${meeting.id}/transcript`
            : `/meetings/${meeting.id}`"
          class="meeting-row"
        >
          <div class="date-block">
            <b>{{ splitDate(meeting.date).day }}</b>
            <span>{{ splitDate(meeting.date).year }}.{{ splitDate(meeting.date).month }}</span>
          </div>

          <div class="row-main">
            <h2>{{ meeting.title }}</h2>
            <div class="row-meta">
              <span class="chip">{{ meeting.topic }}</span>
              <span>{{ meeting.start_time }} 开始 · {{ meeting.duration_min }} 分钟 · {{ meeting.location }}</span>
            </div>
          </div>

          <div class="row-side">
            <span
              class="status"
              :data-status="meeting.audio_status === 'failed' ? 'failed' : meeting.status"
            >
              <i></i>{{ meeting.audio_status === 'failed' ? '转写失败' : statusText[meeting.status] }}
            </span>
            <span class="row-count">
              {{ meeting.audio_status === 'failed'
                ? '录音已保留 · 可点开重试'
                : `${meeting.items_count} 条纪要 · ${meeting.participants_count} 人` }}
            </span>
          </div>

          <span class="row-arrow" aria-hidden="true">→</span>
        </RouterLink>

        <button
          type="button"
          class="row-delete"
          :aria-label="`删除会议「${meeting.title}」`"
          @click="askDelete(meeting)"
        >
          删除
        </button>
      </div>

      <AppEmpty v-if="isEmpty" description="没有符合条件的会议，可更换关键词或清除筛选。" />
      <template v-else>
        <p class="list-end">{{ keyword.trim() || status ? '找到' : '共' }} {{ total }} 场</p>
        <div v-if="hasMore" class="load-more">
          <button type="button" class="btn btn-ghost" :disabled="loadingMore" @click="loadMore">
            {{ loadingMore ? '正在加载…' : `加载更多（还有 ${total - items.length} 场）` }}
          </button>
          <p v-if="moreError" class="form-error">加载更多失败：{{ moreError }}</p>
        </div>
      </template>
    </div>

    <!-- 删除会议：手打标题 + 软删除 + 可撤销 -->
    <div v-if="deleting" class="modal-mask" @click.self="closeDelete">
      <div class="modal modal-confirm" role="dialog" aria-modal="true" aria-label="删除会议">
        <div class="modal-head">
          <h2>删除会议？</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="closeDelete">×</button>
        </div>
        <p class="modal-hint">
          「{{ deleting.title }}」将从会议库中移除，但不会真正删除：原文、纪要与修改记录都会保留，
          删除后可在列表顶部撤销。为避免误操作，请完整输入会议标题。
        </p>

        <label class="field-label" for="delete-confirm-title">输入会议标题以确认</label>
        <input
          id="delete-confirm-title"
          v-model="deleteInput"
          class="input"
          type="text"
          :placeholder="deleting.title"
          @keyup.enter="doDelete"
        />
        <p class="modal-count">
          已输入 {{ deleteInput.trim().length }} / {{ deleting.title.length }} 字
          <template v-if="!deleteReady">· 需与标题完全一致</template>
        </p>

        <p v-if="deleteError" class="form-error">{{ deleteError }}</p>

        <div class="modal-actions">
          <span class="modal-spacer"></span>
          <button type="button" class="btn btn-ghost" :disabled="deleteBusy" @click="closeDelete">
            取消
          </button>
          <button
            type="button"
            class="btn btn-danger"
            :disabled="!deleteReady || deleteBusy"
            @click="doDelete"
          >
            {{ deleteBusy ? '正在删除…' : '确认删除' }}
          </button>
        </div>
      </div>
    </div>
  </main>
</template>
