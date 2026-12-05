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
    title: '录音直接进',
    desc: '录音丢进来，或者把转写稿贴进来就行，分句和时间点它自己对齐，不用先拿手整理一遍。',
  },
  {
    no: '02',
    title: '把话理清楚',
    desc: '一场会里谁定了什么、什么还悬着、谁得接着做什么，分开摆好。原文没说的人和日期，它不编。',
  },
  {
    no: '03',
    title: '指回原话',
    desc: '点一条，能看到它出自哪句原话、在录音的哪一分钟；对不上的会单独标出来。',
  },
]

const steps = [
  { no: '01', title: '丢进来', desc: '录音或转写稿' },
  { no: '02', title: '分开', desc: '按说话人切段' },
  { no: '03', title: '理一遍', desc: '成能用的条目' },
  { no: '04', title: '人过目', desc: '对回原话再定' },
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
            会开完了，话还在录音里。先把录音转成文字，再让模型按条目整理好；点一条就能看到原话出处，
            没对上也会标出来，不用把整场会重听。
          </p>

          <div class="masthead-actions">
            <RouterLink to="/meetings" class="btn btn-primary">
              进会议库看看
              <span class="btn-arrow">→</span>
            </RouterLink>
            <RouterLink to="/meetings/m-04" class="btn btn-ghost">先看一份现成纪要</RouterLink>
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
              <dt>小时录音</dt>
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
        <h2 class="section-title">开完会不用急着补记录</h2>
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
        <h2 class="section-title">一段录音，最后怎么变成能用的东西</h2>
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
