<script setup lang="ts">
/**
 * 轻量提示条：原项目用 Element Plus 的 el-alert，仅为了 success / warning / error
 * 三种浅色提示。自己实现后首屏少加载一整个组件库，配色也回到本项目的纸面体系。
 */
withDefaults(
  defineProps<{
    type?: 'success' | 'warning' | 'error' | 'info'
    title?: string
    description?: string
    closable?: boolean
    showIcon?: boolean
  }>(),
  {
    type: 'info',
    title: '',
    description: '',
    closable: false,
    showIcon: false,
  },
)

defineEmits<{ close: [] }>()
</script>

<template>
  <div class="app-alert" :class="`is-${type}`" role="alert">
    <span v-if="showIcon" class="app-alert-icon" aria-hidden="true">
      <svg v-if="type === 'success'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="12" cy="12" r="9" />
        <path d="m8.5 12.4 2.4 2.4 4.6-5" />
      </svg>
      <svg v-else-if="type === 'warning'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 4 21 20H3L12 4Z" />
        <path d="M12 10v4.2" />
        <circle cx="12" cy="17.2" r="0.6" fill="currentColor" stroke="none" />
      </svg>
      <svg v-else-if="type === 'error'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="12" cy="12" r="9" />
        <path d="m9 9 6 6m0-6-6 6" />
      </svg>
      <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="12" cy="12" r="9" />
        <path d="M12 11v5" />
        <circle cx="12" cy="8" r="0.6" fill="currentColor" stroke="none" />
      </svg>
    </span>

    <div class="app-alert-body">
      <p v-if="title" class="app-alert-title">{{ title }}</p>
      <p v-if="description" class="app-alert-desc">{{ description }}</p>
      <div v-if="$slots.default" class="app-alert-extra"><slot /></div>
    </div>

    <button
      v-if="closable"
      type="button"
      class="app-alert-close"
      aria-label="关闭提示"
      @click="$emit('close')"
    >
      ×
    </button>
  </div>
</template>
