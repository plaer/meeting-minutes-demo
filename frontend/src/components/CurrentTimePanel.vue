<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import { fetchCurrentTime } from '../api/time'
import type { TimeInfo } from '../types'

/** 自动重新校准的间隔（毫秒） */
const SYNC_INTERVAL = 30_000

const info = ref<TimeInfo | null>(null)
const loading = ref(false)
const error = ref('')

// 以上一次后端返回的时间戳为基准，本地每秒推进，避免每秒打一次接口。
// 用「本地当前时刻 - 校准时刻」而不是累加 1 秒：标签页被冻结再回来时不会越走越慢。
const clockMs = ref(Date.now())
let syncedAt = Date.now()

let tickTimer: number | undefined
let syncTimer: number | undefined

const pad = (value: number) => String(value).padStart(2, '0')

const display = computed(() => {
  if (!info.value) return null
  const date = new Date(info.value.timestamp * 1000 + (clockMs.value - syncedAt))
  return {
    time: `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`,
    date: `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`,
    weekday: `星期${'日一二三四五六'[date.getDay()]}`,
  }
})

async function sync(): Promise<void> {
  if (loading.value) return
  loading.value = true
  try {
    info.value = await fetchCurrentTime()
    syncedAt = Date.now()
    clockMs.value = syncedAt
    error.value = ''
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    loading.value = false
  }
}

/** 从后台切回来时立刻对一次表，别让用户盯着一个停住的时钟 */
function onVisibility(): void {
  if (document.hidden) return
  clockMs.value = Date.now()
  void sync()
}

onMounted(() => {
  void sync()
  tickTimer = window.setInterval(() => {
    clockMs.value = Date.now()
  }, 1000)
  syncTimer = window.setInterval(() => {
    void sync()
  }, SYNC_INTERVAL)
  document.addEventListener('visibilitychange', onVisibility)
})

onBeforeUnmount(() => {
  if (tickTimer) window.clearInterval(tickTimer)
  if (syncTimer) window.clearInterval(syncTimer)
  document.removeEventListener('visibilitychange', onVisibility)
})
</script>

<template>
  <section class="clock" aria-label="当前时间">
    <div class="clock-main">
      <div class="clock-head">
        <span class="clock-label"><i class="dot"></i>现在 · 本地时间</span>
        <button class="text-btn" type="button" :disabled="loading" @click="sync">
          {{ loading ? '校准中' : '校准' }}
        </button>
      </div>

      <div v-if="display" class="clock-time">{{ display.time }}</div>
      <div v-if="display" class="clock-date">{{ display.date }} · {{ display.weekday }}</div>

      <AppSkeleton v-if="!display && loading" :rows="2" animated class="clock-skeleton" />
      <p v-if="!display && !loading && !error" class="clock-empty">时间还没对上，点一下「校准」。</p>
    </div>

    <div v-if="error" class="clock-side">
      <p class="clock-error">时间没取到，刷新页面试试。</p>
    </div>
  </section>
</template>
