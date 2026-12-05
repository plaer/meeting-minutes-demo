<script setup lang="ts">
/** 轻量骨架屏：替代 Element Plus 的 el-skeleton，保持加载时的版式占位。 */
const props = withDefaults(defineProps<{ rows?: number; animated?: boolean }>(), {
  rows: 4,
  animated: false,
})

const widths = [100, 94, 98, 86, 96, 74, 90, 62]

function rowWidth(index: number): string {
  return `${widths[(index - 1) % widths.length]}%`
}
</script>

<template>
  <div class="app-skeleton" :class="{ 'is-animated': props.animated }" aria-hidden="true">
    <span
      v-for="index in props.rows"
      :key="index"
      class="app-skeleton-row"
      :style="{ width: rowWidth(index) }"
    ></span>
  </div>
</template>
