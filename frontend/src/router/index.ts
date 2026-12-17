import { createRouter, createWebHistory } from 'vue-router'
import { stripApiKeyFromUrl } from '@/api/client'
import { MODEL_ORDER } from '@/specs/models'
import type { ModelId } from '@/types/gateway'
import OverviewView from '@/views/OverviewView.vue'
import WorkspaceView from '@/views/WorkspaceView.vue'
import TasksView from '@/views/TasksView.vue'

stripApiKeyFromUrl()

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'overview',
      component: OverviewView,
    },
    {
      path: '/models/:modelId',
      name: 'workspace',
      component: WorkspaceView,
      beforeEnter: (to) => {
        const mid = String(to.params.modelId || '') as ModelId
        if (!MODEL_ORDER.includes(mid)) {
          return { name: 'overview' }
        }
        return true
      },
    },
    {
      path: '/tasks',
      name: 'tasks',
      component: TasksView,
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: '/',
    },
  ],
})

export default router
