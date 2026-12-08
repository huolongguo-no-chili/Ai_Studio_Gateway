<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import ModelApiDocPane from '@/components/common/ModelApiDocPane.vue'
import ResourceCapsuleGroup from '@/components/common/ResourceCapsuleGroup.vue'
import ParamAccordion from '@/components/controls/ParamAccordion.vue'
import SchemaParamList from '@/components/controls/SchemaParamList.vue'
import { MODEL_SPECS } from '@/specs/models'
import { useWorkspaceStore } from '@/stores/workspace'
import type { ModelId } from '@/types/gateway'

const props = defineProps<{
  modelId: ModelId
}>()

const ws = useWorkspaceStore()
const activeView = ref<'workbench' | 'apidoc'>('workbench')
const mobileDrawerOpen = ref(false)
const settingsScrollEl = ref<HTMLElement | null>(null)

const spec = computed(() => MODEL_SPECS[props.modelId])
const form = computed(() => ws.forms[props.modelId])

watch(
  () => props.modelId,
  async () => {
    mobileDrawerOpen.value = false
    await nextTick()
    if (settingsScrollEl.value) {
      settingsScrollEl.value.scrollTop = 0
    }
  },
)
</script>

<template>
  <div class="workspace-shell">
    <!-- 顶栏始终单行；窄屏资源区支持独立横向滚动。 -->
    <header class="ws-topbar" data-testid="workspace-topbar">
      <div class="ws-top-capsules">
        <div class="ws-brand">
          <img :src="spec.logo" :alt="spec.shortName" class="ws-logo" />
          <div class="ws-titles">
            <div class="ws-name-row">
              <h1 class="ws-name">{{ spec.shortName }}</h1>
              <span class="ws-tag">{{ spec.tag }}</span>
            </div>
            <div class="ws-repo" :title="spec.summary">{{ spec.summary }}</div>
          </div>
        </div>
        <ResourceCapsuleGroup :model-id="modelId" compact />
      </div>

      <div class="ws-top-actions">
        <div class="view-seg">
          <button
            type="button"
            class="seg-btn"
            :class="{ active: activeView === 'workbench' }"
            @click="activeView = 'workbench'"
          >
            工作台
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ active: activeView === 'apidoc' }"
            @click="activeView = 'apidoc'"
          >
            API 文档
          </button>
        </div>

        <button
          v-if="activeView === 'workbench'"
          type="button"
          class="btn-pill drawer-toggle-btn"
          data-testid="workspace-drawer-toggle"
          @click="mobileDrawerOpen = !mobileDrawerOpen"
        >
          参数面板
        </button>
      </div>
    </header>

    <!-- API 接入文档视图 -->
    <div v-if="activeView === 'apidoc'" class="ws-apidoc-body">
      <ModelApiDocPane :model-id="modelId" />
    </div>

    <!-- 统一双栏工作台主体 (主舞台 StagePane + 定宽 340px 参数栏 SettingsCol) -->
    <div v-else class="ws-body">
      <section class="ws-stage-col">
        <slot />
      </section>

      <!-- < 1080px 滑出式抽屉遮罩 -->
      <div
        v-if="mobileDrawerOpen"
        class="drawer-backdrop"
        @click="mobileDrawerOpen = false"
      ></div>

      <!-- 右栏：顶部固定小标题+重置，下方纯块级独立内滚（展开「次要参数」100% 完整可滚到底） -->
      <aside
        class="ws-settings-col"
        :class="{ 'drawer-open': mobileDrawerOpen }"
        data-testid="workspace-settings-col"
      >
        <div class="settings-fixed-head">
          <span class="settings-title">参数配置</span>
          <button
            type="button"
            class="reset-btn"
            @click="ws.resetForm(modelId)"
          >
            重置默认
          </button>
        </div>

        <div ref="settingsScrollEl" class="settings-scroll" data-testid="settings-scroll">
          <!-- 主要参数常驻 -->
          <SchemaParamList
            :model-id="modelId"
            :controls="spec.primaryControls"
            :form="form"
          />

          <!-- 次要参数（无 overflow: hidden 裁切隐患，展开后自然撑开滚动高度） -->
          <ParamAccordion
            v-if="spec.secondaryControls.length > 0"
            title="次要参数"
            :count="spec.secondaryControls.length"
          >
            <SchemaParamList
              :model-id="modelId"
              :controls="spec.secondaryControls"
              :form="form"
            />
          </ParamAccordion>
        </div>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.workspace-shell {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}

.ws-topbar {
  height: var(--header-height);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 18px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-light);
  white-space: nowrap;
}

.ws-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex: 1;
}

.ws-logo {
  width: 28px;
  height: 28px;
  object-fit: contain;
  flex-shrink: 0;
}

.ws-titles {
  min-width: 0;
}

.ws-name-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ws-name {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  white-space: nowrap;
}

.ws-tag {
  padding: 1px 8px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.ws-repo {
  font-size: 11.5px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.ws-top-capsules {
  display: flex;
  align-items: center;
  flex: 1;
  min-width: 0;
  gap: 12px;
}

.ws-top-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.view-seg {
  display: inline-flex;
  padding: 3px;
  border-radius: var(--radius-pill);
  background: var(--bg-tint);
}

.seg-btn {
  height: 28px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
}

.seg-btn.active {
  background: var(--bg-surface);
  color: var(--primary);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}

.drawer-toggle-btn {
  display: none;
}

.ws-apidoc-body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.ws-body {
  position: relative;
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--settings-width);
  overflow: hidden;
}

.ws-stage-col {
  min-width: 0;
  min-height: 0;
  height: 100%;
  overflow: hidden;
}

.ws-settings-col {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--bg-surface);
  border-left: 1px solid var(--border-light);
  overflow: hidden;
}

.settings-fixed-head {
  height: 44px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 18px;
  border-bottom: 1px solid var(--border-light);
  background: var(--bg-subtle);
}

.settings-title {
  font-size: 13px;
  font-weight: 700;
}

.reset-btn {
  font-size: 12px;
  font-weight: 600;
  color: var(--primary);
}

/* 核心反裁剪规范：纯块级独立纵向滚动容器，严禁对内部折叠面板做 flex-shrink 压缩 */
.settings-scroll {
  display: block;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 16px 18px 36px;
}

.drawer-backdrop {
  display: none;
}

/* 中小屏幕 (< 1080px) 平滑切换为右侧滑出抽屉浮层 Slide-over Drawer */
@media (max-width: 1080px) {
  .drawer-toggle-btn {
    display: inline-flex;
  }

  .ws-body {
    grid-template-columns: minmax(0, 1fr);
  }

  .ws-settings-col {
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    width: min(340px, 100%);
    z-index: 40;
    box-shadow: -12px 0 32px rgba(15, 23, 42, 0.14);
    transform: translateX(100%);
    transition: transform 0.2s ease;
  }

  .ws-settings-col.drawer-open {
    transform: translateX(0);
  }

  .drawer-backdrop {
    display: block;
    position: absolute;
    inset: 0;
    z-index: 30;
    background: rgba(15, 23, 42, 0.25);
  }
}

@media (max-width: 900px) {
  .ws-topbar { gap: 6px; padding: 0 6px; }
  .ws-repo, .ws-tag { display: none; }
  .ws-name { font-size: 13.5px; }
  .ws-top-actions { gap: 4px; }
  .seg-btn, .drawer-toggle-btn { padding: 0 8px; }
}

@media (max-width: 700px) {
  .ws-brand { flex: none; }
  .ws-top-capsules {
    gap: 8px;
    overflow-x: auto;
    scrollbar-width: thin;
  }
  .ws-top-capsules :deep(.capsule-group.compact) { width: 276px; }
  .view-seg .seg-btn.active { display: none; }
}
</style>
