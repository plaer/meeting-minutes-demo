<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'

import { uploadRecording } from '../api/audio'

const router = useRouter()

const title = ref('')
const heldAt = ref(defaultHeldAt())
const participants = ref('')
const file = ref<File | null>(null)
const uploading = ref(false)
const transcoding = ref(false)
const error = ref('')
const notice = ref('')

// 录音状态
const recording = ref(false)
const seconds = ref(0)
let context: AudioContext | null = null
let source: MediaStreamAudioSourceNode | null = null
let processor: ScriptProcessorNode | null = null
let stream: MediaStream | null = null
let chunks: Float32Array[] = []
let timer: number | null = null

const recordedBlob = ref<Blob | null>(null)
const recordedUrl = ref('')
const dragActive = ref(false)
/** 选中的文件转成 WAV 后的时长与体积，用于上传前的确认 */
const pickedMeta = ref<{ duration: number; size: number } | null>(null)

function formatDuration(total: number): string {
  const secs = Math.max(0, Math.round(total))
  return `${String(Math.floor(secs / 60)).padStart(2, '0')}:${String(secs % 60).padStart(2, '0')}`
}

const durationText = computed(() => formatDuration(seconds.value))
const chosenName = computed(() => file.value?.name || (recordedBlob.value ? '现场录音.wav' : ''))
const chosenMeta = computed(() => {
  if (file.value && pickedMeta.value) {
    return `${formatDuration(pickedMeta.value.duration)} · ${(pickedMeta.value.size / 1024 / 1024).toFixed(1)}MB（已转 16k WAV）`
  }
  if (recordedBlob.value) {
    return `${formatDuration(seconds.value)} · ${(recordedBlob.value.size / 1024 / 1024).toFixed(1)}MB`
  }
  return ''
})

function defaultHeldAt(): string {
  const now = new Date()
  now.setMinutes(now.getMinutes() - now.getTimezoneOffset())
  return now.toISOString().slice(0, 16)
}

/** 浏览器采样率通常是 44.1k/48k，后端只收 16k 单声道 16bit：录完就降采样并编码 WAV */
function encodeWav(samples: Float32Array, sampleRate: number): Blob {
  const targetRate = 16000
  const ratio = sampleRate / targetRate
  const length = Math.round(samples.length / ratio)
  const mono = new Float32Array(length)
  for (let i = 0; i < length; i += 1) {
    const start = Math.floor(i * ratio)
    const end = Math.min(samples.length, Math.floor((i + 1) * ratio))
    let sum = 0
    for (let j = start; j < end; j += 1) sum += samples[j] ?? 0
    mono[i] = end > start ? sum / (end - start) : 0
  }
  const buffer = new ArrayBuffer(44 + mono.length * 2)
  const view = new DataView(buffer)
  const write = (offset: number, text: string): void => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i))
  }
  write(0, 'RIFF')
  view.setUint32(4, 36 + mono.length * 2, true)
  write(8, 'WAVE')
  write(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, 1, true)
  view.setUint32(24, targetRate, true)
  view.setUint32(28, targetRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  write(36, 'data')
  view.setUint32(40, mono.length * 2, true)
  let offset = 44
  for (let i = 0; i < mono.length; i += 1, offset += 2) {
    const sample = Math.max(-1, Math.min(1, mono[i]))
    view.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true)
  }
  return new Blob([view], { type: 'audio/wav' })
}

async function startRecording(): Promise<void> {
  error.value = ''
  clearPicked()
  chunks = []
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    context = new AudioContext()
    source = context.createMediaStreamSource(stream)
    processor = context.createScriptProcessor(4096, 1, 1)
    processor.onaudioprocess = (event) => {
      chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)))
    }
    source.connect(processor)
    processor.connect(context.destination)
    recording.value = true
    seconds.value = 0
    timer = window.setInterval(() => {
      seconds.value += 1
    }, 1000)
  } catch (err) {
    error.value = `麦克风没打开：${(err as Error).message}。不想查权限的话，直接传个录音也行。`
  }
}

function stopRecording(): void {
  if (!recording.value) return
  recording.value = false
  if (timer !== null) window.clearInterval(timer)
  timer = null
  processor?.disconnect()
  source?.disconnect()
  stream?.getTracks().forEach((track) => track.stop())
  const rate = context?.sampleRate || 48000
  void context?.close()
  processor = null
  source = null
  stream = null
  context = null
  if (!chunks.length) return
  const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0)
  const merged = new Float32Array(total)
  let offset = 0
  for (const chunk of chunks) {
    merged.set(chunk, offset)
    offset += chunk.length
  }
  recordedBlob.value = encodeWav(merged, rate)
  recordedUrl.value = URL.createObjectURL(recordedBlob.value)
  chunks = []
}

function downmix(buffer: AudioBuffer): Float32Array {
  const channels = Math.min(buffer.numberOfChannels, 2)
  if (channels === 1) return buffer.getChannelData(0)
  const left = buffer.getChannelData(0)
  const right = buffer.getChannelData(1)
  const mixed = new Float32Array(left.length)
  for (let i = 0; i < left.length; i += 1) mixed[i] = (left[i] + right[i]) / 2
  return mixed
}

function clearPicked(): void {
  file.value = null
  pickedMeta.value = null
  recordedBlob.value = null
  if (recordedUrl.value) {
    URL.revokeObjectURL(recordedUrl.value)
    recordedUrl.value = ''
  }
}

/** 上传的 mp3 / m4a 等浏览器能解码的音频，在前端统一转成 16k 单声道 WAV */
async function transcodeFile(picked: File): Promise<{ file: File; duration: number }> {
  const maxBytes = 30 * 1024 * 1024
  if (picked.size > maxBytes) {
    throw new Error('文件超过 30MB，先切出要整理的那一段')
  }
  const context = new AudioContext()
  try {
    const array = await picked.arrayBuffer()
    const buffer = await context.decodeAudioData(array)
    const blob = encodeWav(downmix(buffer), buffer.sampleRate)
    const base = picked.name.replace(/\.(mp3|m4a|aac|wav|ogg|flac|webm)$/i, '') || '录音'
    return {
      file: new File([blob], `${base}.wav`, { type: 'audio/wav' }),
      duration: buffer.duration,
    }
  } finally {
    void context.close()
  }
}

/** 选文件和拖拽共用一条处理链：先清掉旧选择，再解码、降采样、转 WAV */
async function handlePickedFile(picked: File): Promise<void> {
  error.value = ''
  notice.value = ''
  clearPicked()
  transcoding.value = true
  try {
    const converted = await transcodeFile(picked)
    file.value = converted.file
    pickedMeta.value = { duration: converted.duration, size: converted.file.size }
    notice.value = `已经处理好（原文件 ${picked.name}，${(picked.size / 1024 / 1024).toFixed(1)}MB）`
  } catch (err) {
    const message = (err as Error).message
    error.value = message.includes('30MB')
      ? message
      : '这个文件读不了。换一个文件试试，支持 WAV / MP3 / M4A。'
  } finally {
    transcoding.value = false
  }
}

async function onFile(event: Event): Promise<void> {
  const target = event.target as HTMLInputElement
  const picked = target.files?.[0] ?? null
  // 清空 value，重新选同一个文件也会触发 change
  target.value = ''
  if (picked) await handlePickedFile(picked)
}

async function onDrop(event: DragEvent): Promise<void> {
  dragActive.value = false
  const picked = event.dataTransfer?.files?.[0]
  if (picked) await handlePickedFile(picked)
}

async function submit(): Promise<void> {
  if (uploading.value) return
  const blob = file.value ?? recordedBlob.value
  if (!blob) {
    error.value = '还没选录音。录一段，或者传个文件都行。'
    return
  }
  if (!title.value.trim()) {
    error.value = '标题还空着。后面项目页要靠它认来源。'
    return
  }
  uploading.value = true
  error.value = ''
  notice.value = ''
  try {
    const result = await uploadRecording({
      file: blob,
      filename: chosenName.value,
      title: title.value.trim(),
      // 传本地墙上时间，不传 UTC：后端按本地日期/时刻落库；toISOString 会把
      // 19:30 变成 11:30，跨零点还会把会议日期错一天。
      heldAt: `${heldAt.value}:00`,
      participants: participants.value.split(/[,，、]/).map((name) => name.trim()).filter(Boolean),
    })
    const meetingId = result.meeting.id
    if (result.audio.transcript_status === 'failed') {
      notice.value = `录音留住了，但这次没转成：${result.audio.asr_error || '没给具体原因'}。进校对页可以再试一次。`
    } else {
      notice.value = '转写完成，请对照录音校对；确认后再生成会议纪要。'
    }
    await router.push(`/meetings/${meetingId}/transcript`)
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    uploading.value = false
  }
}

onBeforeUnmount(() => {
  if (recording.value) stopRecording()
  if (recordedUrl.value) URL.revokeObjectURL(recordedUrl.value)
})
</script>

<template>
  <main id="main" class="page record-page" tabindex="-1">
    <header class="band page-band">
      <p class="eyebrow">录音导入</p>
      <h1 class="page-title">导入会议录音</h1>
      <p class="page-desc">
        录音先进来转写，不直接丢给模型。机器听错的地方，先对着录音改一遍，确认了再往下走。
      </p>
    </header>

    <AppAlert v-if="notice" type="success" :closable="false" show-icon :title="notice" class="page-notice" />
    <AppAlert v-if="error" type="error" :closable="false" show-icon :title="error" class="page-error" />

    <div class="record-grid">
      <section class="card">
        <div class="card-head"><h2>1. 录音或上传文件</h2><span class="card-note">上传后自动处理</span></div>

        <div class="recorder">
          <button
            type="button"
            class="record-btn"
            :class="{ 'is-recording': recording }"
            :disabled="uploading"
            @click="recording ? stopRecording() : startRecording()"
          >
            <span class="record-dot"></span>
            {{ recording ? '停止录音' : '开始录音' }}
          </button>
          <span class="record-time mono">{{ durationText }}</span>
          <span class="record-hint">{{ recording ? '麦克风开着，说吧' : '不想录？下面直接传' }}</span>
        </div>

        <div class="record-divider" aria-hidden="true"><span>或者</span></div>

        <label
          class="dropzone"
          :class="{ 'is-drag': dragActive, 'is-busy': transcoding }"
          for="rec-file"
          @dragover.prevent="dragActive = true"
          @dragleave.self.prevent="dragActive = false"
          @drop.prevent="onDrop"
        >
          <input
            id="rec-file"
            type="file"
            accept="audio/*,.mp3,.m4a,.aac,.wav,.ogg,.flac,.webm"
            class="dropzone-input"
            @change="onFile"
          />
          <span class="dropzone-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
              <path d="M12 16V4m0 0 4 4m-4-4-4 4" />
              <path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" />
            </svg>
          </span>
          <span class="dropzone-title">
            {{ transcoding ? '正在转换录音格式…' : file ? '换一个文件' : '把录音拖到这里，或点一下选文件' }}
          </span>
          <span class="dropzone-hint">
            {{ file ? '已在本机转成 16k 单声道 WAV，不经过第三方服务' : 'WAV / MP3 / M4A / AAC / OGG · 不超过 30MB' }}
          </span>
        </label>

        <div v-if="chosenName" class="picked-file">
          <span class="picked-name">{{ chosenName }}</span>
          <span v-if="chosenMeta" class="picked-meta">{{ chosenMeta }}</span>
          <button type="button" class="link-btn" @click="clearPicked">不要这个</button>
        </div>

        <audio v-if="recordedUrl" :src="recordedUrl" controls class="audio-player" />
      </section>

      <section class="card">
        <div class="card-head"><h2>2. 会议信息</h2></div>
        <label class="field-label" for="rec-title">这场会叫什么</label>
        <input id="rec-title" v-model="title" class="input" type="text" maxlength="100" placeholder="比如：分享会检查与物资工具启动" />

        <label class="field-label" for="rec-date">什么时候</label>
        <input id="rec-date" v-model="heldAt" class="input" type="datetime-local" />

        <label class="field-label" for="rec-people">都有谁（逗号隔开）</label>
        <input id="rec-people" v-model="participants" class="input" type="text" placeholder="周老师, 林舟, 李思远" />

        <p class="record-tip">
          参会人只用来留个底。任务负责人只认原句里明确认领的人，原文没提就留空，不会自己编一个。
        </p>
        <button type="button" class="btn btn-primary" :disabled="uploading || transcoding || !chosenName" @click="submit">
          {{ transcoding ? '正在转…' : uploading ? '正在听写，大概十秒…' : '传上去，开始转写' }}
        </button>
      </section>
    </div>
  </main>
</template>
