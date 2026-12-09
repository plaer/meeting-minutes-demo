<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import CurrentTimePanel from '../components/CurrentTimePanel.vue'
import ContourPlot from '../components/ContourPlot.vue'
import { fetchMeetingStats, type MeetingStats } from '../api/meetings'

const stats = ref<MeetingStats | null>(null)
const failed = ref(false)

/** 小时数保留一位小数；数据没回来时页面显示占位符而不是误导性的 0 */
const hours = computed(() =>
  stats.value ? Math.round((stats.value.minutes / 60) * 10) / 10 : null,
)

const capabilities = [
  {
    no: '01',
    title: '录音与转写',
    desc: '上传录音或粘贴转写稿，自动分句并对齐时间点，不必先手工整理。',
  },
  {
    no: '02',
    title: '结构化整理',
    desc: '会议决议、待确认议题、行动项分开呈现；原文未提及的负责人与截止时间不补写。',
  },
  {
    no: '03',
    title: '原文溯源',
    desc: '每条结论可定位到原句与录音时间，对不上的单独标注，便于人工复核。',
  },
]

const steps = [
  { no: '01', title: '导入', desc: '录音或转写稿' },
  { no: '02', title: '转写', desc: '按句子切分' },
  { no: '03', title: '整理', desc: '生成结构化条目' },
  { no: '04', title: '确认', desc: '对回原文再定稿' },
]

onMounted(async () => {
  try {
    // 一次聚合查询覆盖整个会议库，不再为了算总数一页页翻列表
    stats.value = await fetchMeetingStats()
  } catch {
    failed.value = true
  }
})
</script>

<template>
  <main id="main" class="home" tabindex="-1">
    <section class="band masthead">
      <ContourPlot :lines="40" />

      <div class="masthead-inner">
        <div class="masthead-copy">
          <p class="masthead-kicker">南京农业大学 · AI 协同开发实战训练营</p>
          <h1 class="masthead-title">
            把一场会议的<br />
            <span class="accent">声音</span>，变成<br />
            能核对的纪要。
          </h1>
          <p class="masthead-lede">
            会议结束后，录音仍留在文件里。先转写为文本，再由模型按条目整理成纪要；
            每条结论都可回溯到原句与录音时间，未对上的条目单独标注，无需整场重听。
          </p>

          <div class="masthead-actions">
            <RouterLink to="/meetings" class="btn btn-primary">
              查看会议库
              <span class="btn-arrow">→</span>
            </RouterLink>
            <RouterLink to="/meetings/m-04" class="btn btn-ghost">打开示例纪要</RouterLink>
          </div>
        </div>

        <aside class="masthead-side">
          <CurrentTimePanel />
          <dl class="masthead-stats" :class="{ 'is-muted': failed }" :aria-busy="!stats && !failed">
            <div>
              <dd>{{ stats?.meetings ?? '—' }}</dd>
              <dt>场会议</dt>
            </div>
            <div>
              <dd>{{ stats?.items ?? '—' }}</dd>
              <dt>条纪要</dt>
            </div>
            <div>
              <dd>{{ hours ?? '—' }}</dd>
              <dt>小时会议</dt>
            </div>
            <div>
              <dd>{{ stats?.people ?? '—' }}</dd>
              <dt>参会人次</dt>
            </div>
          </dl>
        </aside>
      </div>
    </section>

    <section class="section">
      <div class="section-head">
        <p class="section-kicker">能力 · Capabilities</p>
        <h2 class="section-title">会议结束，纪要已经成形</h2>
      </div>
      <div class="cap-grid">
        <article v-for="cap in capabilities" :key="cap.no" class="cap-card">
          <span class="cap-no">{{ cap.no }}</span>
          <h3>{{ cap.title }}</h3>
          <p>{{ cap.desc }}</p>
        </article>
      </div>
    </section>

    <section class="section">
      <div class="section-head">
        <p class="section-kicker">流程 · Pipeline</p>
        <h2 class="section-title">从一段录音到一份可核对的纪要</h2>
      </div>
      <ol class="pipeline">
        <li v-for="step in steps" :key="step.no" class="pipeline-step">
          <span class="pipeline-no">{{ step.no }}</span>
          <b>{{ step.title }}</b>
          <small>{{ step.desc }}</small>
        </li>
      </ol>
    </section>
  </main>
</template>
