<script setup lang="ts">
import { ref } from 'vue'
import { RouterView, useRouter } from 'vue-router'

import AppNav from './components/AppNav.vue'

const router = useRouter()
/** 路由分包加载提示：140ms 内完成的导航不显示，避免一闪而过 */
const routeLoading = ref(false)
let showTimer: number | undefined
let hideTimer: number | undefined

function clearTimers(): void {
  window.clearTimeout(showTimer)
  window.clearTimeout(hideTimer)
}

router.beforeEach((to, from) => {
  if (to.path === from.path) return
  clearTimers()
  showTimer = window.setTimeout(() => {
    routeLoading.value = true
  }, 140)
  // 导航被「未保存修改」这类离开守卫取消时不会触发 afterEach，
  // 留一个兜底计时器，别让进度条永远挂在顶部。
  hideTimer = window.setTimeout(() => {
    routeLoading.value = false
  }, 10_000)
})

router.afterEach(() => {
  clearTimers()
  routeLoading.value = false
})

router.onError(() => {
  clearTimers()
  routeLoading.value = false
})

/** 过渡兜底：标签页切到后台时 transitionend 不一定回来，页面会卡在 opacity:0。
 *  320ms 后主动摘掉过渡类，宁可少一段动画，也不能让整页看不见。
 *  正常情况 Vue 会先自己摘掉，这里只是空跑一次。 */
function unstuck(el: Element): void {
  window.setTimeout(() => {
    el.classList.remove(
      'page-enter-from',
      'page-enter-active',
      'page-leave-from',
      'page-leave-active',
      'page-leave-to',
    )
    ;(el as HTMLElement).style.opacity = ''
    ;(el as HTMLElement).style.transform = ''
  }, 320)
}
</script>

<template>
  <div class="app-shell">
    <a class="skip-link" href="#main">跳到主要内容</a>
    <div class="route-progress" :class="{ 'is-on': routeLoading }" aria-hidden="true"></div>

    <AppNav />

    <RouterView v-slot="{ Component }">
      <Transition name="page" mode="out-in" @enter="unstuck" @leave="unstuck">
        <component :is="Component" />
      </Transition>
    </RouterView>

    <footer class="app-footer">
      <span>会议纪要 · 南京农业大学 AI 协同开发实战训练营</span>
      <span class="app-footer-meta">演示数据 · 人物与会议均为虚构</span>
    </footer>
  </div>
</template>
