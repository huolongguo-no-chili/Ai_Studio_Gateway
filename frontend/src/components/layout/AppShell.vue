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

const healthDotClass = computed(() => {
  if (conn.authError) return 'warn'
  if (health.value?.status === 'ok') return 'ok'
  return ''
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
    <!-- 极简清爽纯白顶栏 TopBar (固定 56px，Gemini 四角星渐变标志 + 柔和雾蓝灰轻胶囊) -->
    <header class="global-topbar" data-testid="global-topbar">
      <div class="topbar-brand" role="button" tabindex="0" title="返回总览" @click="router.push('/')">
        <span class="brand-mark" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor">
            <path d="M12 2C12.7 7.1 16.9 11.3 22 12C16.9 12.7 12.7 16.9 12 22C11.3 16.9 7.1 12.7 2 12C7.1 11.3 11.3 7.1 12 2Z" />
          </svg>
        </span>
        <span class="brand-title">AI Studio</span>
        <span class="brand-ver">v{{ (health?.version || '5.0').split('.').slice(0, 2).join('.') }}</span>
      </div>

      <div class="topbar-pills">
        <!-- 算力状态轻胶囊（点击返回总览） -->
        <button
          type="button"
          class="status-chip"
          data-testid="topbar-compute-pill"
          title="查看算力与显存详情"
          @click="router.push('/')"
        >
          <span class="dot" :class="healthDotClass"></span>
          <template v-if="health">
            <span class="pill-strong">{{ (health.gpu_name || '本地模式').replace(/^NVIDIA\s+/i, '') }}</span>
            <span class="pill-sep">·</span>
            <span>显存 {{ (health.vram_used_gb ?? 0).toFixed(1) }}/{{ (health.vram_total_gb ?? 0).toFixed(0) }}G</span>
            <span class="pill-sep">·</span>
            <span>内存 {{ (health.ram_used_gb ?? 0).toFixed(1) }}/{{ (health.ram_total_gb ?? 0).toFixed(0) }}G</span>
          </template>
          <template v-else-if="conn.authError">
            <span class="pill-warn">需验证密钥</span>
          </template>
          <template v-else>
            <span class="pill-muted">连接中...</span>
          </template>
        </button>

        <!-- API Key 极简轻锁胶囊（悬停查看完整网关地址） -->
        <button
          type="button"
          class="conn-pill"
          :class="{ 'is-unauth': conn.authError }"
          data-testid="topbar-auth-pill"
          :title="`当前网关：${hostLabel}（点击配置 API Key 或切换网关）`"
          @click="conn.showAuthModal = true"
        >
          <svg class="lock-ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <rect x="3" y="11" width="18" height="11" rx="2" />
            <path d="M7 11V7a5 5 0 0 1 10 0v4" />
          </svg>
          <span class="conn-status">
            {{ conn.authError ? '需配密钥' : conn.apiKey ? '密钥已配' : 'API Key' }}
          </span>
        </button>
      </div>
    </header>

    <!-- 下方主体容器 -->
    <div class="app-body">
      <!-- 纯净 Material 3 常驻 92px 大图标垂直导航栏（#f0f4f9 雾蓝灰无硬框，无红点噪点） -->
      <aside class="nav-rail" aria-label="主导航">
        <div class="rail-top">
          <button
            type="button"
            class="rail-item"
            :class="{ active: route.name === 'overview' }"
            title="算力与模型总览"
            @click="router.push('/')"
          >
            <div class="rail-icon-pill">
              <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" stroke-width="1.9">
                <rect x="3" y="3" width="7" height="7" rx="1.5" />
                <rect x="14" y="3" width="7" height="7" rx="1.5" />
                <rect x="14" y="14" width="7" height="7" rx="1.5" />
                <rect x="3" y="14" width="7" height="7" rx="1.5" />
              </svg>
            </div>
            <span class="rail-label">总览</span>
          </button>

          <div class="rail-divider"></div>

          <div class="rail-models">
            <button
              v-for="m in orderedSpecs"
              :key="m.id"
              type="button"
              class="rail-item"
              :class="{ active: activeModelId === m.id }"
              :title="`${m.shortName} (${m.tag})`"
              @click="router.push(`/models/${m.id}`)"
            >
              <div class="rail-icon-pill">
                <img :src="m.logo" :alt="m.shortName" class="vendor-svg" />
                <span
                  v-if="resStore.getModelStatus(m.id)?.in_vram"
                  class="rail-resident-dot"
                  title="已驻留 GPU 显存"
                ></span>
                <span
                  v-else-if="resStore.getModelStatus(m.id)?.in_ram"
                  class="rail-resident-dot ram-only"
                  title="已常驻系统内存"
                ></span>
              </div>
              <span class="rail-label">{{ m.railName }}</span>
            </button>
          </div>

          <div class="rail-divider"></div>

          <button
            type="button"
            class="rail-item"
            :class="{ active: route.name === 'tasks' }"
            title="任务队列与执行详情"
            @click="router.push('/tasks')"
          >
            <div class="rail-icon-pill">
              <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" stroke-width="1.9">
                <line x1="8" y1="6" x2="21" y2="6" />
                <line x1="8" y1="12" x2="21" y2="12" />
                <line x1="8" y1="18" x2="21" y2="18" />
                <line x1="3" y1="6" x2="3.01" y2="6" />
                <line x1="3" y1="12" x2="3.01" y2="12" />
                <line x1="3" y1="18" x2="3.01" y2="18" />
              </svg>
              <span
                v-if="(health?.running_tasks || 0) + (health?.queue_length || 0) > 0"
                class="rail-badge"
              >
                {{ (health?.running_tasks || 0) + (health?.queue_length || 0) }}
              </span>
            </div>
            <span class="rail-label">任务队列</span>
          </button>
        </div>

        <div class="rail-bottom">
          <button
            type="button"
            class="rail-foot-btn"
            title="一键复制当前网关 Base URL"
            @click="copyGatewayOrigin"
          >
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2">
              <rect x="9" y="9" width="13" height="13" rx="2" />
              <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
            </svg>
            <span>复制地址</span>
          </button>

          <button
            type="button"
            class="rail-foot-btn"
            title="打开 FastAPI OpenAPI /docs 文档"
            @click="openSwaggerDocs"
          >
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <polyline points="14 2 14 8 20 8" />
            </svg>
            <span>Docs</span>
          </button>
        </div>
      </aside>

      <!-- 主内容纯白视口 -->
      <main class="shell-main">
        <slot />
      </main>
    </div>

    <!-- Gemini 底部悬浮轻通知胶囊（脱离文档流，零布局偏移） -->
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
  background: var(--bg-page);
}

.global-topbar {
  height: var(--topbar-height);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 22px;
  background: var(--bg-page);
  border-bottom: 1px solid var(--border-soft);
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
  border-radius: 10px;
  background: var(--gemini-grad);
  color: #ffffff;
  flex-shrink: 0;
}

.brand-title {
  font-size: 18px;
  font-weight: 500;
  letter-spacing: -0.015em;
  color: var(--text-main);
}

.brand-ver {
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 500;
}

.topbar-pills {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.status-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.status-chip:hover {
  background: var(--bg-hover);
  color: var(--text-main);
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #9aa0a6;
  flex-shrink: 0;
}

.dot.ok {
  background: #1e8e3e;
}

.dot.warn {
  background: #f9ab00;
}

.pill-strong {
  font-weight: 500;
  color: var(--text-main);
}

.pill-sep {
  color: #b8c2d0;
}

.pill-warn {
  color: var(--warn);
}

.pill-muted {
  color: var(--text-muted);
}

.conn-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  padding: 0 10px 0 13px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
  color: var(--text-muted);
  border: 1.5px solid transparent;
  font-size: 12.5px;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.conn-pill:hover {
  background: var(--bg-hover);
  color: var(--text-main);
}

.conn-pill.is-unauth {
  background: var(--warn-bg);
  border-color: var(--warn-border);
  color: var(--warn);
}

.lock-ico {
  flex-shrink: 0;
  color: var(--text-muted);
}

.conn-pill.is-unauth .lock-ico {
  color: var(--warn);
}

.conn-host {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-secondary);
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.conn-status {
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  background: var(--bg-page);
  color: var(--primary);
  font-size: 11.5px;
  font-weight: 500;
}

.conn-pill.is-unauth .conn-status {
  background: #fde293;
  color: var(--warn);
}

@media (max-width: 820px) {
  .brand-ver {
    display: none;
  }
}

@media (max-width: 720px) {
  .status-chip {
    display: none;
  }
}

@media (max-width: 520px) {
  .global-topbar {
    padding: 0 12px;
  }

  .conn-host {
    display: none;
  }

  .brand-title {
    font-size: 16px;
  }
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
  justify-content: space-between;
  padding: 12px 6px;
  background: var(--bg-panel);
  user-select: none;
  overflow-y: auto;
  overflow-x: hidden;
}

.rail-top {
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 100%;
}

.rail-divider {
  width: 56px;
  height: 1px;
  background: #dde4ee;
  margin: 8px 0;
  flex-shrink: 0;
}

.rail-models {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
}

.rail-item {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 5px 2px;
  border-radius: var(--radius-md);
  color: var(--text-secondary);
  text-align: center;
  margin-bottom: 3px;
  transition: color 0.14s ease;
}

.rail-item:hover {
  color: var(--text-main);
}

.rail-item:hover .rail-icon-pill {
  background: var(--bg-hover);
}

.rail-icon-pill {
  position: relative;
  width: 56px;
  height: 36px;
  border-radius: var(--radius-pill);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: background-color 0.16s ease, transform 0.14s ease;
}

.rail-item.active .rail-icon-pill {
  background: var(--primary-soft);
  color: var(--accent-on-soft);
}

.rail-item.active .rail-label {
  color: var(--accent-on-soft);
  font-weight: 500;
}

.vendor-svg {
  width: 24px;
  height: 24px;
  object-fit: contain;
  display: block;
}

/* 仅在驻留显存(绿)或常驻内存(蓝)时低调展示，无杂乱红点 */
.rail-resident-dot {
  position: absolute;
  top: 4px;
  right: 9px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #1e8e3e;
  box-shadow: 0 0 0 2px var(--bg-panel);
}

.rail-resident-dot.ram-only {
  background: var(--primary);
}

.rail-badge {
  position: absolute;
  top: -1px;
  right: 6px;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  min-width: 18px;
  height: 18px;
  padding: 0 4px;
  border-radius: var(--radius-pill);
  background: var(--primary);
  color: #ffffff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.rail-label {
  font-size: 12px;
  font-weight: 500;
  line-height: 1.25;
  width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rail-bottom {
  width: 100%;
  padding-top: 8px;
  border-top: 1px solid #dde4ee;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}

.rail-foot-btn {
  width: 100%;
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  padding: 7px 4px;
  border-radius: var(--radius-sm);
  color: var(--text-secondary);
  font-size: 11px;
  font-weight: 500;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.rail-foot-btn:hover {
  background: var(--bg-hover);
  color: var(--text-main);
}

.shell-main {
  flex: 1;
  min-width: 0;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  background: var(--bg-page);
}

.toast-stack {
  position: fixed;
  bottom: 22px;
  right: 22px;
  z-index: 1200;
  display: flex;
  flex-direction: column;
  gap: 8px;
  pointer-events: none;
}

.toast-card {
  pointer-events: auto;
  padding: 10px 18px;
  border-radius: var(--radius-pill);
  background: #303134;
  color: #ffffff;
  font-size: 13.5px;
  font-weight: 500;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.18);
}

.toast-card.ok {
  background: #137333;
}

.toast-card.warn {
  background: #b06000;
}

.toast-card.err {
  background: #c5221f;
}
</style>
