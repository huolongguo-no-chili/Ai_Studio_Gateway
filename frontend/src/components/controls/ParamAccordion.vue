<script setup lang="ts">
import { nextTick, ref } from 'vue'

withDefaults(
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

const expanded = ref(false)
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
  margin-top: 10px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-light);
  background: var(--bg-surface);
}

.accordion-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  height: 40px;
  padding: 0 12px;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  text-align: left;
}

.param-accordion.open .accordion-trigger {
  border-bottom-left-radius: 0;
  border-bottom-right-radius: 0;
  border-bottom: 1px solid var(--border-light);
}

.accordion-trigger:hover {
  background: var(--bg-hover);
}

.acc-title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-main);
}

.acc-pill {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 11.5px;
  font-weight: 600;
}

.accordion-body {
  display: block;
  padding: 14px 12px 6px;
  overflow: visible;
}
</style>
