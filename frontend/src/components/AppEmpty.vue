<script setup lang="ts">
/** 轻量空状态：替代 Element Plus 的 el-empty，只保留一张图标 + 一句说明。 */
withDefaults(defineProps<{ description?: string }>(), {
  description: '这里还没有内容。',
})
</script>

<template>
  <div class="app-empty" role="status">
    <svg class="app-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M4 13.5V18a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4.5" />
      <path d="M4 13.5h4l1.4 2h5.2l1.4-2h4" />
      <path d="M6.2 4h11.6L20 13.5H4L6.2 4Z" />
    </svg>
    <p class="app-empty-text">{{ description }}</p>
    <slot />
  </div>
</template>
