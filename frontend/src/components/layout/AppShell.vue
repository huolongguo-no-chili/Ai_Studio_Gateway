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
const health = computed(() => resStore.health)

const hostLabel = computed(() => {
  try {
    return new URL(conn.currentOrigin()).host
  } catch {
    return conn.currentOrigin()
  }
})

async function copyGatewayOrigin(): Promise<void> {
  const origin = conn.currentOrigin()
  try {
    await navigator.clipboard.writeText(origin)
    conn.notify(`已复制网关地址：${origin}`, 'ok')
  } catch {
    conn.notify(`当前网关地址：${origin}`, 'info')
  }
}

function openSwaggerDocs(): void {
  const docsUrl = `${conn.currentOrigin()}/docs`
  window.open(docsUrl, '_blank', 'noopener,noreferrer')
}
</script>

<template>
  <div class="app-root">
    <!-- 顶层固定 56px TopBar (永不换行，全局展示品牌、算力轻胶囊与网关连接/API Key 胶囊) -->
    <header class="global-topbar" data-testid="global-topbar">
      <div class="topbar-brand" role="button" tabindex="0" @click="router.push('/')">
        <span class="brand-mark">AI</span>
        <span class="brand-title">AI Studio Gateway</span>
        <span class="brand-sub">多模态云端调度工作台</span>
      </div>

      <div class="topbar-pills">
        <!-- 算力状态轻胶囊 -->
        <div class="compute-pill" data-testid="topbar-compute-pill">
          <template v-if="health">
            <span class="pill-strong">{{ health.gpu_name || 'CPU 模式' }}</span>
            <span class="pill-sep">·</span>
            <span>VRAM {{ health.vram_used_gb.toFixed(1) }}/{{ health.vram_total_gb.toFixed(1) }}G</span>
            <span class="pill-sep">·</span>
            <span>RAM {{ health.ram_used_gb.toFixed(1) }}/{{ health.ram_total_gb.toFixed(1) }}G</span>
          </template>
          <template v-else-if="conn.authError">
            <span class="pill-warn">等待验证管理密钥</span>
          </template>
          <template v-else>
            <span class="pill-muted">正在连接网关算力...</span>
          </template>
        </div>

        <!-- 后端地址 / API Key 状态胶囊 -->
        <button
          type="button"
          class="conn-pill"
          :class="{ 'is-unauth': conn.authError }"
          data-testid="topbar-auth-pill"
          @click="conn.showAuthModal = true"
        >
          <span class="conn-host">{{ hostLabel }}</span>
          <span class="conn-status">
            {{ conn.authError ? '需配密钥' : conn.apiKey ? '密钥已配' : '连接设置' }}
          </span>
        </button>
      </div>
    </header>

    <!-- 下方主体容器 (calc(100dvh - 56px)) -->
    <div class="app-body">
      <!-- 92px 常驻无红点左侧导航栏 -->
      <aside class="nav-rail" aria-label="主导航">
        <button
          type="button"
          class="rail-item"
          :class="{ active: route.name === 'overview' }"
          @click="router.push('/')"
        >
          <div class="rail-icon-pill">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="2">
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
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M9 6h11M9 12h11M9 18h11M5 6h.01M5 12h.01M5 18h.01" stroke-linecap="round" />
              </svg>
            </div>
            <span class="rail-label">任务中心</span>
          </button>

          <button
            type="button"
            class="rail-item"
            title="一键复制当前网关 Base URL"
            @click="copyGatewayOrigin"
          >
            <div class="rail-icon-pill">
              <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2">
                <rect x="9" y="9" width="11" height="11" rx="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </svg>
            </div>
            <span class="rail-label">复制地址</span>
          </button>

          <button
            type="button"
            class="rail-item"
            title="打开 FastAPI OpenAPI /docs 文档"
            @click="openSwaggerDocs"
          >
            <div class="rail-icon-pill">
              <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                <path d="M14 2v6h6M8 13h8M8 17h6" stroke-linecap="round" />
              </svg>
            </div>
            <span class="rail-label">Docs</span>
          </button>
        </div>
      </aside>

      <!-- 主内容视口 -->
      <main class="shell-main">
        <slot />
      </main>
    </div>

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
.app-root {
  display: flex;
  flex-direction: column;
  width: 100vw;
  height: 100dvh;
  overflow: hidden;
  background: var(--bg-app);
}

.global-topbar {
  height: var(--topbar-height);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 18px;
  background: #e9eff8;
  border-bottom: 1px solid #d6e0ef;
  white-space: nowrap;
  user-select: none;
}

.topbar-brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  min-width: 0;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: var(--primary);
  color: #ffffff;
  font-size: 13px;
  font-weight: 800;
  flex-shrink: 0;
}

.brand-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--text-main);
}

.brand-sub {
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  background: rgba(11, 87, 208, 0.09);
  color: var(--primary);
  font-size: 11.5px;
  font-weight: 600;
}

@media (max-width: 820px) {
  .brand-sub {
    display: none;
  }
}

.topbar-pills {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.compute-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

@media (max-width: 720px) {
  .compute-pill {
    display: none;
  }
}

@media (max-width: 520px) {
  .global-topbar {
    padding: 0 10px;
  }

  .conn-host {
    display: none;
  }

  .brand-title {
    font-size: 13.5px;
  }
}

.pill-strong {
  font-weight: 700;
  color: var(--text-main);
}

.pill-sep {
  color: var(--border-strong);
}

.pill-warn {
  color: var(--warn);
  font-weight: 600;
}

.pill-muted {
  color: var(--text-muted);
}

.conn-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 32px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  font-size: 12px;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.conn-pill:hover {
  border-color: var(--primary);
  background: var(--primary-soft-bg);
}

.conn-pill.is-unauth {
  border-color: var(--warn-border);
  background: var(--warn-bg);
}

.conn-host {
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--text-secondary);
  max-width: 190px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.conn-status {
  padding: 1px 7px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 11px;
  font-weight: 700;
}

.conn-pill.is-unauth .conn-status {
  background: #fde293;
  color: var(--warn);
}

.app-body {
  flex: 1;
  min-height: 0;
  display: flex;
  overflow: hidden;
}

.nav-rail {
  width: var(--rail-width);
  height: 100%;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 8px 6px;
  background: #eaf0f9;
  border-right: 1px solid var(--border-light);
  user-select: none;
  overflow-y: auto;
}

.rail-divider {
  width: 44px;
  height: 1px;
  background: #d2dceb;
  margin: 5px 0;
  flex-shrink: 0;
}

.rail-models {
  flex: 1;
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
}

.rail-bottom {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  padding-top: 6px;
  border-top: 1px solid #d2dceb;
}

.rail-item {
  width: 78px;
  padding: 5px 4px;
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  color: var(--text-secondary);
  transition: background-color 0.14s ease, color 0.14s ease;
}

.rail-item:hover {
  background: rgba(11, 87, 208, 0.08);
}

.rail-icon-pill {
  width: 48px;
  height: 28px;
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
  background: #d8eddf;
}

.rail-item.active {
  color: var(--primary);
  font-weight: 700;
}

.vendor-svg {
  width: 19px;
  height: 19px;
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

@media (max-width: 640px) {
  .nav-rail {
    width: 54px;
    padding: 6px 3px;
  }

  .rail-item {
    width: 48px;
    padding: 4px 2px;
  }

  .rail-icon-pill {
    width: 38px;
    height: 26px;
  }

  .rail-label {
    font-size: 9.5px;
    max-width: 46px;
  }
}

.shell-main {
  flex: 1;
  min-width: 0;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.toast-stack {
  position: fixed;
  top: 66px;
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
