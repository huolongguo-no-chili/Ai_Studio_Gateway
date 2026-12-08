<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import ModelApiDocPane from '@/components/ModelApiDocPane.vue'
import ResourceCapsuleGroup from '@/components/ResourceCapsuleGroup.vue'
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
    <!-- 顶栏固定 60px：模型品牌 + 零位移三槽资源胶囊 + 工作台/API 切换 -->
    <header class="ws-topbar" data-testid="workspace-topbar">
      <div class="ws-brand">
        <img :src="spec.logo" :alt="spec.shortName" class="ws-logo" />
        <div class="ws-titles">
          <div class="ws-name-row">
            <h1 class="ws-name">{{ spec.shortName }}</h1>
            <span class="ws-tag">{{ spec.tag }}</span>
          </div>
          <div class="ws-repo">{{ spec.repo }}</div>
        </div>
      </div>

      <div class="ws-top-right">
        <ResourceCapsuleGroup :model-id="modelId" compact />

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
            API 接入
          </button>
        </div>

        <button
          v-if="activeView === 'workbench'"
          type="button"
          class="btn-pill drawer-toggle-btn"
          @click="mobileDrawerOpen = !mobileDrawerOpen"
        >
          参数设置
        </button>
      </div>
    </header>

    <!-- API 接入文档视图 -->
    <div v-if="activeView === 'apidoc'" class="ws-apidoc-body">
      <ModelApiDocPane :model-id="modelId" />
    </div>

    <!-- 统一锁定视口双栏工作台主体 (calc(100dvh - 60px)) -->
    <div v-else class="ws-body">
      <!-- 左栏：自适应结果舞台 + 底部操作坞 -->
      <section class="ws-stage-col">
        <slot />
      </section>

      <!-- 窄屏抽屉遮罩 -->
      <div
        v-if="mobileDrawerOpen"
        class="drawer-backdrop"
        @click="mobileDrawerOpen = false"
      ></div>

      <!-- 右栏：纯块级独立滚动参数栏（展开「次要参数」永不压缩裁剪） -->
      <aside
        class="ws-settings-col"
        :class="{ 'drawer-open': mobileDrawerOpen }"
        data-testid="workspace-settings-col"
      >
        <div ref="settingsScrollEl" class="settings-scroll" data-testid="settings-scroll">
          <div class="settings-head">
            <span class="settings-title">推理参数配置</span>
            <button
              type="button"
              class="reset-btn"
              @click="ws.resetForm(modelId)"
            >
              恢复默认
            </button>
          </div>

          <!-- 主要参数 -->
          <SchemaParamList
            :model-id="modelId"
            :controls="spec.primaryControls"
            :form="form"
          />

          <!-- 次要参数（纯块级展开，100% 完整可滚到底） -->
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
  height: 100dvh;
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
}

.ws-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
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

.ws-top-right {
  display: flex;
  align-items: center;
  gap: 10px;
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
  height: 100%;
  min-height: 0;
  background: var(--bg-surface);
  border-left: 1px solid var(--border-light);
  overflow: hidden;
}

/* 关键反裁剪法则：使用 display: block + overflow-y: auto，严禁 flex-column 挤压折叠面板 */
.settings-scroll {
  display: block;
  height: 100%;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 14px 16px 36px;
}

.settings-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
}

.settings-title {
  font-size: 13.5px;
  font-weight: 700;
}

.reset-btn {
  font-size: 12px;
  font-weight: 600;
  color: var(--primary);
}

.drawer-backdrop {
  display: none;
}

@media (max-width: 1120px) {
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
    width: min(360px, 90vw);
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
</style>
