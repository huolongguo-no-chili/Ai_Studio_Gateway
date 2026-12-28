<script setup lang="ts">
import { nextTick, ref } from 'vue'

const props = withDefaults(
  defineProps<{
    title?: string
    count?: number
    defaultOpen?: boolean
  }>(),
  {
    title: '次要参数',
    count: 0,
    defaultOpen: false,
  },
)

const expanded = ref(props.defaultOpen)
const rootEl = ref<HTMLElement | null>(null)

async function toggle(): Promise<void> {
  expanded.value = !expanded.value
  if (expanded.value) {
    await nextTick()
    rootEl.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
}
</script>

<template>
  <!-- 纯块级自然延展容器：严禁 overflow: hidden 或 flex-shrink 压缩裁剪 -->
  <div ref="rootEl" class="param-accordion" :class="{ open: expanded }" data-testid="secondary-params">
    <button
      type="button"
      class="accordion-trigger"
      :aria-expanded="expanded"
      data-testid="secondary-params-toggle"
      @click="toggle"
    >
      <span class="acc-title">{{ title }}</span>
      <span class="acc-pill">{{ expanded ? '收起' : `展开 (${count} 项)` }}</span>
    </button>

    <div v-if="expanded" class="accordion-body" data-testid="secondary-params-body">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.param-accordion {
  display: block;
  margin-top: 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-soft);
  background: var(--bg-page);
}

.accordion-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  height: 44px;
  padding: 0 14px;
  border-radius: var(--radius-md);
  background: var(--bg-page);
  text-align: left;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.param-accordion.open .accordion-trigger {
  border-bottom-left-radius: 0;
  border-bottom-right-radius: 0;
  border-bottom: 1px solid var(--border-soft);
}

.accordion-trigger:hover {
  background: var(--bg-subtle);
}

.acc-title {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-secondary);
}

.param-accordion.open .acc-title {
  color: var(--primary);
}

.acc-pill {
  font-size: 12px;
  font-weight: 500;
  color: var(--text-muted);
}

.param-accordion.open .acc-pill {
  color: var(--primary);
}

.accordion-body {
  display: block;
  padding: 16px 14px 4px;
  overflow: visible;
}
</style>
