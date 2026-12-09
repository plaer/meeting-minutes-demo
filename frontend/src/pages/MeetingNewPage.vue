<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'

import { createMeeting } from '../api/meetings'
import ContourPlot from '../components/ContourPlot.vue'

const router = useRouter()

const pad = (value: number) => String(value).padStart(2, '0')

const toInputValue = (date: Date) =>
  `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`

const form = reactive({
  title: '',
  heldAt: toInputValue(new Date()),
  transcript: '',
})

const participants = ref<string[]>([])
const tagInput = ref('')
const submitting = ref(false)
const error = ref('')

const chars = computed(() => form.transcript.trim().length)

/** 下限 50 字、上限 10 万字：和 backend 的 MIN_TEXT_CHARS / MAX_TEXT_CHARS 保持一致。
 *  先在页面上说清楚，别让人点一次「确认」才被 40003 / 40004 打回来。 */
const MIN_CHARS = 50
const MAX_CHARS = 100000
const charsLeft = computed(() => Math.max(0, MIN_CHARS - chars.value))
const tooLong = computed(() => chars.value > MAX_CHARS)
const charsTone = computed(() => (tooLong.value ? 'over' : charsLeft.value ? 'short' : 'ok'))

const canSubmit = computed(
  () =>
    !submitting.value &&
    !!form.title.trim() &&
    !!form.heldAt &&
    chars.value >= MIN_CHARS &&
    !tooLong.value,
)

const sample = [
  '周老师：今天先过一下接口文档，响应包体和错误码是重点。',
  '林舟：统一包体已经按 code / message / data / trace_id 落地，前端只拆一层。',
  '陈然：错误码希望给一张清单，404 和 422 分开说明，别混在一起。',
  '周老师：这周五前把清单补完，下周开始接入模型抽取。',
].join('\n')

function addTag(): void {
  const name = tagInput.value.trim()
  if (!name) return
  if (!participants.value.includes(name)) participants.value.push(name)
  tagInput.value = ''
}

function removeTag(index: number): void {
  participants.value.splice(index, 1)
}

function fillSample(): void {
  form.transcript = sample
}

function validate(): string {
  if (!form.title.trim()) return '给这场会起个名字吧'
  if (form.title.length > 100) return '标题有点长，100 字以内就行'
  if (!form.heldAt) return '时间还没选'
  if (chars.value < MIN_CHARS) return `原文还差 ${charsLeft.value} 字，至少 ${MIN_CHARS} 字才够模型读`
  if (tooLong.value) return `原文太长了，先删到 ${MAX_CHARS} 字以内`
  return ''
}

async function submit(): Promise<void> {
  if (submitting.value) return
  const message = validate()
  if (message) {
    error.value = message
    return
  }
  submitting.value = true
  error.value = ''
  try {
    const created = await createMeeting({
      title: form.title.trim(),
      held_at: `${form.heldAt}:00`,
      participants: participants.value,
      transcript: form.transcript.trim(),
    })
    await router.push(`/meetings/${created.id}`)
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main id="main" class="page form-page" tabindex="-1">
    <header class="band page-band">
      <ContourPlot :lines="20" />
      <RouterLink to="/meetings" class="back-link">← 返回会议库</RouterLink>
      <p class="eyebrow">New meeting · 手敲一份</p>
      <h1 class="page-title">新建会议</h1>
      <p class="page-desc">粘贴转写稿即可先归档会议主题、时间、参会人与原文；需要生成纪要时，进入详情页再执行整理。</p>
    </header>

    <form class="form-card" novalidate @submit.prevent="submit">
      <div class="field">
        <label class="field-label" for="title">这场会叫什么<i>*</i></label>
        <div class="field-body">
          <div class="input-wrap">
            <input
              id="title"
              v-model="form.title"
              class="input"
              type="text"
              maxlength="100"
              placeholder="比如：接口文档交付评审"
            />
            <span class="counter">{{ form.title.length }}/100</span>
          </div>
        </div>
      </div>

      <div class="field">
        <label class="field-label" for="held">什么时候开的<i>*</i></label>
        <div class="field-body">
          <input id="held" v-model="form.heldAt" class="input input-narrow" type="datetime-local" />
        </div>
      </div>

      <div class="field field-tags">
        <label class="field-label" for="tag">都谁在</label>
        <div class="field-body">
          <div class="tags">
            <span v-for="(name, index) in participants" :key="name" class="tag-chip">
              {{ name }}
              <button type="button" :aria-label="`移除 ${name}`" @click="removeTag(index)">×</button>
            </span>
            <input
              id="tag"
              v-model="tagInput"
              class="tag-input"
              type="text"
              placeholder="打个名字，回车加进去"
              @keydown.enter.prevent="addTag"
              @blur="addTag"
            />
          </div>
        </div>
      </div>

      <div class="field field-textarea">
        <label class="field-label" for="transcript">会上说了什么<i>*</i></label>
        <div class="field-body">
          <textarea
            id="transcript"
            v-model="form.transcript"
            class="textarea"
            rows="9"
            placeholder="转写稿或速记贴这儿，一人一行，写上「姓名：」就行（比如 赵沐：……）"
          />
          <div class="field-foot">
            <span class="counter" :data-tone="charsTone">
              {{ chars }} 字
              <template v-if="tooLong">（太长了，先删到 {{ MAX_CHARS }} 字以内）</template>
              <template v-else-if="charsLeft">（还差 {{ charsLeft }} 字，凑够 {{ MIN_CHARS }} 字）</template>
              <template v-else>（够了，再长会自动分段读）</template>
            </span>
            <button type="button" class="link-btn" @click="fillSample">不想写？用段示例</button>
          </div>
        </div>
      </div>

      <p v-if="error" class="form-error">{{ error }}</p>

      <div class="form-actions">
        <RouterLink to="/meetings" class="btn btn-ghost">先不建了</RouterLink>
        <button class="btn btn-primary" type="submit" :disabled="!canSubmit">
          {{ submitting ? '正在存…' : '保存这场会' }}
        </button>
      </div>
      <p v-if="!form.title.trim() || !chars" class="form-note form-note-warn">
        标题、时间和至少 {{ MIN_CHARS }} 字原文都填上，按钮才会亮。
      </p>

      <p class="form-note">
        原文只存在这台电脑的本地库里。等你在详情页点「整理成纪要」，才会把这段文字发给配置好的模型服务，不会往别处传。
      </p>
    </form>
  </main>
</template>
