import { createRouter, createWebHistory } from 'vue-router'

import HomePage from '../pages/HomePage.vue'

// 路由级分包：首屏只带首页，其余页面点进去再加载。
// 构建后每个页面独立 chunk，首页不再背上「会议详情 + 项目详情 + 录音」的全部代码。
const MeetingsPage = () => import('../pages/MeetingsPage.vue')
const RecordPage = () => import('../pages/RecordPage.vue')
const MeetingNewPage = () => import('../pages/MeetingNewPage.vue')
const MeetingDetailPage = () => import('../pages/MeetingDetailPage.vue')
const TranscriptPage = () => import('../pages/TranscriptPage.vue')
const ProjectsPage = () => import('../pages/ProjectsPage.vue')
const ProjectDetailPage = () => import('../pages/ProjectDetailPage.vue')

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'home', component: HomePage, meta: { title: '首页' } },
    { path: '/meetings', name: 'meetings', component: MeetingsPage, meta: { title: '会议库' } },
    {
      path: '/meetings/record',
      name: 'meeting-record',
      component: RecordPage,
      meta: { title: '录音导入' },
    },
    {
      path: '/meetings/new',
      name: 'meeting-new',
      component: MeetingNewPage,
      meta: { title: '新建会议' },
    },
    {
      path: '/meetings/:id',
      name: 'meeting-detail',
      component: MeetingDetailPage,
      props: true,
      meta: { title: '会议详情' },
    },
    {
      path: '/meetings/:id/transcript',
      name: 'meeting-transcript',
      component: TranscriptPage,
      props: true,
      meta: { title: '转写校对' },
    },
    { path: '/projects', name: 'projects', component: ProjectsPage, meta: { title: '项目' } },
    {
      path: '/projects/:id',
      name: 'project-detail',
      component: ProjectDetailPage,
      props: true,
      meta: { title: '项目详情' },
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

const BASE_TITLE = '会议纪要 · AI 协同开发实战训练营'

router.afterEach((to) => {
  const title = typeof to.meta.title === 'string' ? to.meta.title : ''
  document.title = title && title !== '首页' ? `${title} · 会议纪要` : BASE_TITLE
})

/** 悬停导航时提前拉取目标页面的 chunk，点下去基本是即开 */
export function prefetchRoute(path: string): void {
  for (const record of router.resolve(path).matched) {
    const component = record.components?.default
    if (typeof component === 'function') {
      void (component as () => Promise<unknown>)().catch(() => {
        // 预取失败不影响正常导航：真正点进去时还会再拉一次
      })
    }
  }
}

export default router
