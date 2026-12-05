<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { isAbortError } from '../api/client'
import { deleteMeeting, fetchMeetings, restoreMeeting } from '../api/meetings'
import ContourPlot from '../components/ContourPlot.vue'
import type { MeetingListItem, MeetingStatus } from '../types'

const filters: { label: string; value: '' | MeetingStatus }[] = [
  { label: '都看看', value: '' },
  { label: '整理好的', value: 'completed' },
  { label: '正在理', value: 'processing' },
  { label: '还没动', value: 'draft' },
]

const statusText: Record<MeetingStatus, string> = {
  completed: '整理好了',
  processing: '正在整理',
  draft: '还没整理',
}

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

async function load(): Promise<void> {
  controller?.abort()
  const current = new AbortController()
  controller = current

  if (hasLoaded.value) refreshing.value = true
  else loading.value = true

  try {
    const data = await fetchMeetings(
      {
        keyword: keyword.value,
        status: status.value,
        page_size: 20,
        include_failed: includeFailed.value,
      },
      { signal: current.signal },
    )
    if (current.signal.aborted) return
    items.value = data.items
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
        点进去，能看纪要，也能顺着每条结论找回原话。
      </p>
    </header>

    <div class="toolbar">
      <label class="search">
        <input
          v-model="keyword"
          type="search"
          placeholder="按标题、主题或者人名找"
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
        新建一场会
        <span class="btn-arrow">+</span>
      </RouterLink>
    </div>

    <AppAlert
      v-if="error"
      type="error"
      :closable="false"
      show-icon
      :title="`会议没加载出来：${error}`"
      description="刷新一下页面再试；如果还是不行，过一会儿再来。"
      class="page-error"
    />

    <div v-if="undoMeeting" class="undo-bar">
      <span>「{{ undoMeeting.title }}」已经挪走了。原文和纪要都还在，想反悔随时点右边。</span>
      <button type="button" class="link-btn" @click="undoMeetingDelete">撤销删除</button>
    </div>

    <AppAlert
      v-if="deleteError"
      type="error"
      :closable="true"
      show-icon
      :title="`没删成：${deleteError}`"
      class="page-error"
      @close="deleteError = ''"
    />

    <div v-if="failedCount" class="attention-bar">
      <span>
        有 {{ failedCount }} 场录音没转成文字，先藏在列表里了。录音和占位原文都没删，可以点开重试。
      </span>
      <button type="button" class="link-btn" @click="includeFailed = !includeFailed">
        {{ includeFailed ? '收起来' : '翻出来重试' }}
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
              <i></i>{{ meeting.audio_status === 'failed' ? '没转成' : statusText[meeting.status] }}
            </span>
            <span class="row-count">
              {{ meeting.audio_status === 'failed'
                ? '录音还留着 · 点开重试'
                : `${meeting.items_count} 条纪要 · ${meeting.participants_count} 人` }}
            </span>
          </div>

          <span class="row-arrow" aria-hidden="true">→</span>
        </RouterLink>

        <button
          type="button"
          class="row-delete"
          :aria-label="`把会议「${meeting.title}」删掉`"
          @click="askDelete(meeting)"
        >
          删除
        </button>
      </div>

      <AppEmpty v-if="isEmpty" description="没找到符合条件的会。换个词，或者把筛选清掉试试。" />
      <p v-else class="list-end">{{ keyword.trim() || status ? '找到' : '共' }} {{ total }} 场</p>
    </div>

    <!-- 删除会议：手打标题 + 软删除 + 可撤销 -->
    <div v-if="deleting" class="modal-mask" @click.self="closeDelete">
      <div class="modal modal-confirm" role="dialog" aria-modal="true" aria-label="删除会议">
        <div class="modal-head">
          <h2>删除这场会议？</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="closeDelete">×</button>
        </div>
        <p class="modal-hint">
          「{{ deleting.title }}」会从会议库消失，但不是真删：原文、纪要、改动记录都还在。
          删完可以点列表顶部的「撤销删除」原样找回来。怕手滑，把标题完整打一遍。
        </p>

        <label class="field-label" for="delete-confirm-title">把标题打一遍</label>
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
          <template v-if="!deleteReady">· 打对了才能删</template>
        </p>

        <p v-if="deleteError" class="form-error">{{ deleteError }}</p>

        <div class="modal-actions">
          <span class="modal-spacer"></span>
          <button type="button" class="btn btn-ghost" :disabled="deleteBusy" @click="closeDelete">
            先不删
          </button>
          <button
            type="button"
            class="btn btn-danger"
            :disabled="!deleteReady || deleteBusy"
            @click="doDelete"
          >
            {{ deleteBusy ? '正在删…' : '确认删除' }}
          </button>
        </div>
      </div>
    </div>
  </main>
</template>
