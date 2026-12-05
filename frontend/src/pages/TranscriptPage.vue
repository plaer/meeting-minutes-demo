<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'

import { confirmTranscript, fetchAudio, patchTranscript, retryTranscribe } from '../api/audio'
import { fetchMeeting } from '../api/meetings'
import type { AudioDetail, MeetingDetail, TranscriptStatus } from '../types'

const props = defineProps<{ id: string }>()
const router = useRouter()

const meeting = ref<MeetingDetail | null>(null)
const audio = ref<AudioDetail | null>(null)
const text = ref('')
const savedText = ref('')
const loading = ref(true)
const saving = ref(false)
const confirming = ref(false)
const error = ref('')
const notice = ref('')

const dirty = computed(() => text.value !== savedText.value)
const tooShort = computed(() => text.value.trim().length < 50)
const confirmed = computed(() => audio.value?.transcript_status === 'confirmed')
const statusText: Record<TranscriptStatus, string> = {
  none: '未上传录音',
  draft: '机器初稿，待校对',
  corrected: '已校对，未确认',
  confirmed: '已确认，可生成纪要',
  failed: '转写失败，可重试',
}
const lowConfidence = computed(() =>
  (audio.value?.segments ?? []).filter((segment) => segment.confidence > 0 && segment.confidence < 0.6),
)
const hasMinutes = computed(() => meeting.value?.has_minutes ?? false)

async function load(): Promise<void> {
  loading.value = true
  try {
    const [detail, audioData] = await Promise.all([fetchMeeting(props.id), fetchAudio(props.id)])
    meeting.value = detail
    audio.value = audioData
    text.value = detail.transcript
    savedText.value = detail.transcript
    error.value = ''
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    loading.value = false
  }
}

async function save(): Promise<void> {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    const result = await patchTranscript(props.id, text.value)
    audio.value = result.audio
    savedText.value = result.transcript
    text.value = result.transcript
    notice.value = '已保存。文字修改后，原确认状态失效，请重新确认。'
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    saving.value = false
  }
}

async function confirm(): Promise<void> {
  if (confirming.value) return
  if (dirty.value) {
    await save()
    if (dirty.value) return
  }
  if (tooShort.value) {
    error.value = '校对文本不足 50 字，请对照录音补全后再确认。'
    return
  }
  confirming.value = true
  error.value = ''
  try {
    await confirmTranscript(props.id)
    notice.value = '文字已确认，可返回生成会议纪要。'
    await router.push(`/meetings/${props.id}`)
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    confirming.value = false
  }
}

async function retry(): Promise<void> {
  try {
    const result = await retryTranscribe(props.id)
    audio.value = result.audio
    notice.value = '已重新转写，请再次对照录音校对。'
    await load()
  } catch (err) {
    error.value = (err as Error).message
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <main id="main" class="page transcript-page" tabindex="-1">
    <header class="band page-band">
      <RouterLink :to="`/meetings/${props.id}`" class="back-link">← 返回会议</RouterLink>
      <p class="eyebrow">转写校对</p>
      <h1 class="page-title">{{ meeting?.title ?? '校对转写文本' }}</h1>
      <p v-if="audio" class="page-desc">
        {{ audio.filename }} · {{ audio.duration_sec.toFixed(1) }} 秒
        <span class="status-chip" :data-state="audio.transcript_status">
          {{ statusText[audio.transcript_status] }}
        </span>
      </p>
    </header>

    <AppAlert v-if="notice" type="success" :closable="false" show-icon :title="notice" class="page-notice" />
    <AppAlert v-if="error" type="error" :closable="false" show-icon :title="error" class="page-error" />
    <AppAlert
      v-if="hasMinutes"
      type="warning"
      :closable="false"
      show-icon
      class="page-notice"
      title="本场会议已生成纪要。修改转写文字后，原确认状态将失效；需重新确认并生成纪要，已写入项目的内容也需复核。"
    />
    <AppSkeleton v-if="loading" :rows="8" animated class="page-skeleton" />

    <div v-else-if="audio" class="transcript-grid">
      <section class="card">
        <div class="card-head"><h2>原始录音</h2><span class="card-note">边听边校对</span></div>
        <audio :src="audio.url" controls class="audio-player" />
        <p class="record-tip">
          这是原始录音文件。转写仅为初稿，置信度较低的句子已标注，请优先校对。
        </p>
        <p v-if="audio.asr_error" class="asr-error">{{ audio.asr_error }}</p>
        <button v-if="audio.transcript_status === 'failed'" type="button" class="btn btn-ghost" @click="retry">
          重新转写
        </button>
      </section>

      <section class="card">
        <div class="card-head">
          <h2>机器转写</h2>
          <span class="card-note">{{ lowConfidence.length }} 句置信度较低</span>
        </div>
        <ul class="segment-list">
          <li v-for="(segment, index) in audio.segments" :key="index" :data-low="segment.confidence < 0.6">
            <span class="segment-index mono">{{ String(index + 1).padStart(2, '0') }}</span>
            <p>{{ segment.text }}</p>
            <span class="segment-conf">{{ (segment.confidence * 100).toFixed(0) }}%</span>
          </li>
        </ul>
        <p v-if="!audio.segments.length" class="side-empty">本次未获取逐句置信度，请整体校对。</p>
      </section>

      <section class="card transcript-editor">
        <div class="card-head">
          <h2>校对文本</h2>
          <span class="card-note">{{ text.trim().length }} 字 · 机器初稿已保留，可随时查看</span>
        </div>
        <p v-if="confirmed" class="record-tip">
          当前为已确认文本。如需修改，保存后状态将变为「已校对，未确认」，需重新确认后才能生成纪要。
        </p>
        <textarea v-model="text" class="textarea" rows="16" />
        <p v-if="tooShort" class="form-error">校对文本不足 50 字，请补全后再确认。</p>
        <div class="editor-actions">
          <button type="button" class="btn btn-ghost" :disabled="saving || !dirty" @click="save">
            {{ saving ? '正在保存…' : '保存校对文本' }}
          </button>
          <button type="button" class="btn btn-primary" :disabled="confirming || confirmed" @click="confirm">
            {{ confirmed ? '文本已确认' : confirming ? '正在确认…' : '确认文本并返回会议' }}
          </button>
        </div>
        <details class="initial-transcript">
          <summary>查看机器初稿</summary>
          <p>{{ audio.initial_transcript }}</p>
        </details>
      </section>
    </div>
  </main>
</template>
