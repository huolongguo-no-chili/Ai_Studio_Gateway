<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { MODEL_ORDER, MODEL_SPECS } from '@/specs/models'
import { useConnectionStore } from '@/stores/connection'
import { useResourcesStore } from '@/stores/resources'

const route = useRoute()
const router = useRouter()
const conn = useConnectionStore()
const resStore = useResourcesStore()

const activeModelId = computed(() =>
  route.name === 'workspace' ? String(route.params.modelId || '') : '',
)

const orderedSpecs = MODEL_ORDER.map((id) => MODEL_SPECS[id])
</script>

<template>
  <div class="app-shell">
    <!-- 92px 常驻无红点左侧导航栏 -->
    <aside class="nav-rail" aria-label="主导航">
      <button
        type="button"
        class="rail-item brand-item"
        :class="{ active: route.name === 'overview' }"
        @click="router.push('/')"
      >
        <div class="rail-icon-pill">
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2">
            <rect x="3" y="3" width="7" height="7" rx="2" />
            <rect x="14" y="3" width="7" height="7" rx="2" />
            <rect x="3" y="14" width="7" height="7" rx="2" />
            <rect x="14" y="14" width="7" height="7" rx="2" />
          </svg>
        </div>
        <span class="rail-label">资源总览</span>
      </button>

      <div class="rail-divider"></div>

      <div class="rail-models">
        <button
          v-for="m in orderedSpecs"
          :key="m.id"
          type="button"
          class="rail-item"
          :class="{
            active: activeModelId === m.id,
            'is-vram': resStore.getModelStatus(m.id)?.in_vram,
          }"
          :title="`${m.shortName} (${m.tag})`"
          @click="router.push(`/models/${m.id}`)"
        >
          <div class="rail-icon-pill">
            <img :src="m.logo" :alt="m.shortName" class="vendor-svg" />
          </div>
          <span class="rail-label">{{ m.railName }}</span>
        </button>
      </div>

      <div class="rail-bottom">
        <button
          type="button"
          class="rail-item"
          :class="{ active: route.name === 'tasks' }"
          @click="router.push('/tasks')"
        >
          <div class="rail-icon-pill">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M9 6h11M9 12h11M9 18h11M5 6h.01M5 12h.01M5 18h.01" stroke-linecap="round" />
            </svg>
          </div>
          <span class="rail-label">任务队列</span>
        </button>

        <button
          type="button"
          class="rail-item"
          title="配置网关地址与 API Key"
          @click="conn.showAuthModal = true"
        >
          <div class="rail-icon-pill">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2">
              <circle cx="8" cy="15" r="4" />
              <path d="M10.85 12.15L19 4m-1 1l2 2m-4 1l2 2" stroke-linecap="round" />
            </svg>
          </div>
          <span class="rail-label">{{ conn.authError ? '需填密钥' : '连接密钥' }}</span>
        </button>
      </div>
    </aside>

    <!-- 主内容视口 (严格 100dvh 锁定) -->
    <main class="shell-main">
      <slot />
    </main>

    <!-- 轻量悬浮通知层 (脱离文档流，绝不引发任何布局偏移) -->
    <div v-if="conn.toasts.length" class="toast-stack" aria-live="polite">
      <div
        v-for="t in conn.toasts"
        :key="t.id"
        class="toast-card"
        :class="t.kind"
      >
        {{ t.text }}
      </div>
    </div>
  </div>
</template>

<style scoped>
.app-shell {
  display: flex;
  width: 100vw;
  height: 100dvh;
  overflow: hidden;
  background: var(--bg-app);
}

.nav-rail {
  width: var(--rail-width);
  height: 100dvh;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 10px 6px;
  background: #eaf0f9;
  border-right: 1px solid var(--border-light);
  user-select: none;
  overflow-y: auto;
}

.rail-divider {
  width: 44px;
  height: 1px;
  background: #d2dceb;
  margin: 6px 0;
  flex-shrink: 0;
}

.rail-models {
  flex: 1;
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}

.rail-bottom {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding-top: 6px;
  border-top: 1px solid #d2dceb;
}

.rail-item {
  width: 78px;
  padding: 6px 4px;
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  color: var(--text-secondary);
  transition: background-color 0.14s ease, color 0.14s ease;
}

.rail-item:hover {
  background: rgba(11, 87, 208, 0.08);
}

.rail-icon-pill {
  width: 48px;
  height: 30px;
  border-radius: 999px;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background-color 0.16s ease;
}

.rail-item.active .rail-icon-pill {
  background: var(--primary-soft);
  color: var(--primary);
}

.rail-item.is-vram:not(.active) .rail-icon-pill {
  background: #dce8fc;
}

.rail-item.active {
  color: var(--primary);
  font-weight: 700;
}

.vendor-svg {
  width: 20px;
  height: 20px;
  object-fit: contain;
}

.rail-label {
  font-size: 11px;
  line-height: 1.2;
  white-space: nowrap;
  max-width: 74px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.shell-main {
  flex: 1;
  min-width: 0;
  height: 100dvh;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.toast-stack {
  position: fixed;
  top: 14px;
  right: 18px;
  z-index: 1200;
  display: flex;
  flex-direction: column;
  gap: 8px;
  pointer-events: none;
}

.toast-card {
  padding: 9px 15px;
  border-radius: var(--radius-md);
  background: #1e293b;
  color: #ffffff;
  font-size: 12.5px;
  font-weight: 600;
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.2);
}

.toast-card.ok {
  background: #146c2e;
}

.toast-card.warn {
  background: #b06000;
}

.toast-card.err {
  background: #b3261e;
}
</style>
