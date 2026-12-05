<script setup lang="ts">
withDefaults(defineProps<{ lines?: number }>(), { lines: 32 })
</script>

<template>
  <svg
    class="band-plot"
    viewBox="0 0 500 550"
    preserveAspectRatio="none"
    fill="none"
    stroke="#a7bf6d"
    stroke-width="1.3"
    aria-hidden="true"
  >
    <path
      v-for="line in lines"
      :key="line"
      :d="`M 0 ${170 + (line - 1) * 8} C 100 ${170 + (line - 1) * 9} 100 ${20 + (line - 1) * 5} 224 ${60 + (line - 1) * 5} S 335 ${270 + (line - 1) * 7} 500 ${100 + (line - 1) * 7}`"
    />
  </svg>
</template>
