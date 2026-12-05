<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

import { prefetchRoute } from '../router'

const route = useRoute()

const links = [
  { name: '首页', to: '/' },
  { name: '会议库', to: '/meetings' },
  { name: '项目', to: '/projects' },
  { name: '录音导入', to: '/meetings/record' },
]

const activePath = computed(() => {
  if (route.path.startsWith('/projects')) return '/projects'
  if (route.path.startsWith('/meetings/record')) return '/meetings/record'
  if (route.path.startsWith('/meetings')) return '/meetings'
  return '/'
})
</script>

<template>
  <header class="nav">
    <RouterLink to="/" class="nav-brand" aria-label="返回首页">
      <span class="nav-mark">AI</span>
      <span class="nav-word">
        <b>会议纪要</b>
        <small>NAU · 协同开发训练营</small>
      </span>
    </RouterLink>

    <nav class="nav-links" aria-label="主导航">
      <RouterLink
        v-for="link in links"
        :key="link.to"
        :to="link.to"
        class="nav-link"
        :class="{ 'is-active': activePath === link.to }"
        :aria-current="activePath === link.to ? 'page' : undefined"
        @mouseenter="prefetchRoute(link.to)"
        @focus="prefetchRoute(link.to)"
      >
        {{ link.name }}
      </RouterLink>
    </nav>

    <span class="nav-state">
      <i class="dot"></i>
      演示环境
    </span>
  </header>
</template>
