<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { fetchProjects } from '../api/projects'
import ContourPlot from '../components/ContourPlot.vue'
import type { ProjectSummary } from '../types'

const projects = ref<ProjectSummary[]>([])
const loading = ref(true)
const error = ref('')

async function load(): Promise<void> {
  loading.value = true
  try {
    projects.value = await fetchProjects()
    error.value = ''
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <main id="main" class="page projects-page" tabindex="-1">
    <header class="band page-band">
      <ContourPlot :lines="22" />
      <p class="eyebrow">好几场会，慢慢攒成一个项目</p>
      <h1 class="page-title">项目</h1>
      <p class="page-desc">
        会开完，先别急着往项目里写。机器把听到的整理成提案，人点过确认，才真正落到当前情况、
        任务和变化里。这里能看到已经定下来的，和还在等你点头的。
      </p>
      <div class="head-actions">
        <RouterLink to="/meetings/record" class="btn btn-primary">录/传一场会</RouterLink>
        <RouterLink to="/meetings" class="btn btn-ghost">去会议库</RouterLink>
      </div>
    </header>

    <AppAlert v-if="error" type="error" :closable="false" show-icon :title="error" class="page-error" />
    <AppSkeleton v-if="loading" :rows="6" animated class="page-skeleton" />

    <section v-else-if="projects.length" class="project-grid">
      <RouterLink
        v-for="project in projects"
        :key="project.id"
        :to="`/projects/${project.id}`"
        class="card project-card"
      >
        <div class="project-card-head">
          <span class="mono project-id">{{ project.id }}</span>
          <span v-if="project.counts.pending" class="pending-badge">
            {{ project.counts.pending }} 条等你点头
          </span>
        </div>
        <h2>{{ project.name }}</h2>
        <p class="project-goal">{{ project.goal || '目标还没写。' }}</p>

        <ul v-if="project.highlights.length" class="project-highlights">
          <li v-for="item in project.highlights" :key="item.label">
            <span class="fact-label">{{ item.label }}</span>
            <span class="fact-value">{{ item.value }}</span>
            <i v-if="item.status === 'conflict'" class="conflict-dot" title="存在冲突说法"></i>
          </li>
        </ul>
        <p v-else class="side-empty">这儿还没定下过什么。</p>

        <div class="project-counts">
          <span>当前情况 {{ project.counts.facts }}</span>
          <span>任务 {{ project.counts.tasks }}</span>
          <span>变化 {{ project.counts.changes }}</span>
          <span>会议 {{ project.counts.meetings }}</span>
        </div>
      </RouterLink>
    </section>

    <section v-else class="empty-gen card">
      <p class="empty-title">还没有项目</p>
      <p class="empty-desc">
        先去会议详情页点「整理进项目」。机器会猜这段内容该归谁；拿不准的，会停下来让你选。
      </p>
    </section>
  </main>
</template>
