import { createApp } from 'vue'

import App from './App.vue'
import AppAlert from './components/AppAlert.vue'
import AppEmpty from './components/AppEmpty.vue'
import AppSkeleton from './components/AppSkeleton.vue'
import router, { prefetchRoute } from './router'

import './styles/main.css'
// 视觉重做：只做覆盖，原样式保留，出问题可单独回退这个文件
import './styles/redesign.css'

const app = createApp(App)
// 三个通用小组件全局注册，页面里直接写 <AppAlert> / <AppSkeleton> / <AppEmpty>
// （已不再依赖 Element Plus：首屏 JS 少一整块组件库）
app.component('AppAlert', AppAlert)
app.component('AppSkeleton', AppSkeleton)
app.component('AppEmpty', AppEmpty)
app.use(router)
app.mount('#app')

// 首屏稳定后再预取最可能去的「会议库」chunk：不跟首屏抢带宽，点导航时基本即开
const warmMeetings = (): void => prefetchRoute('/meetings')
if (typeof window.requestIdleCallback === 'function') {
  window.requestIdleCallback(warmMeetings, { timeout: 2500 })
} else {
  setTimeout(warmMeetings, 1800)
}
