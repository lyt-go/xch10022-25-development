import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import ResurveyView from '@/views/ResurveyView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 补测业务有独立的领单/交接/开工/核销动作与追溯面板，使用专用工作台。
    { path: '/resurvey_order', name: 'resurvey', component: ResurveyView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
