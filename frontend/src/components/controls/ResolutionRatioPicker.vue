<script setup lang="ts">
import { computed } from 'vue'
import {
  resolveFlux3Size,
  resolveMiniMaxSize,
  type SelectOption,
} from '@/specs/models'
import type { ModelId } from '@/types/gateway'

const props = defineProps<{
  modelId: ModelId
  form: Record<string, unknown>
  resolutions: SelectOption[]
  aspectRatios: string[]
  alignMultiple: number
  maxCustomPx: number
}>()

const resolvedPx = computed<[number, number]>(() => {
  const ar = String(props.form.aspect_ratio || '16:9')
  const res = String(props.form.resolution || '480p')
  const custom = Boolean(props.form.custom_size)
  const w = Number(props.form.width || 1024)
  const h = Number(props.form.height || 1024)
  if (props.modelId === 'minimax_h3') {
    return resolveMiniMaxSize(ar, res, custom, w, h)
  }
  return resolveFlux3Size(ar, res, custom, w, h)
})

function toggleCustom(): void {
  const next = !props.form.custom_size
  if (next) {
    const [w, h] = resolvedPx.value
    props.form.width = w
    props.form.height = h
  }
  props.form.custom_size = next
}
</script>

<template>
  <div class="res-picker">
    <div class="res-head">
      <span class="field-label">画面规格</span>
      <span class="px-badge">{{ resolvedPx[0] }} × {{ resolvedPx[1] }} px</span>
    </div>

    <div class="tier-row">
      <button
        v-for="r in resolutions"
        :key="r.value"
        type="button"
        class="tier-btn"
        :class="{ active: !form.custom_size && form.resolution === r.value }"
        @click="
          form.custom_size = false;
          form.resolution = r.value
        "
      >
        {{ r.label }}
      </button>
      <button
        type="button"
        class="tier-btn"
        :class="{ active: Boolean(form.custom_size) }"
        @click="toggleCustom"
      >
        自定义像素
      </button>
    </div>

    <div v-if="!form.custom_size" class="ar-grid">
      <button
        v-for="ar in aspectRatios"
        :key="ar"
        type="button"
        class="ar-chip"
        :class="{ active: form.aspect_ratio === ar }"
        @click="form.aspect_ratio = ar"
      >
        {{ ar }}
      </button>
    </div>

    <div v-else class="custom-px-grid">
      <label class="px-input-group">
        <span>宽 ({{ alignMultiple }}倍数)</span>
        <input
          v-model.number="form.width"
          type="number"
          class="m3-input"
          :min="256"
          :max="maxCustomPx"
          :step="alignMultiple"
        />
      </label>
      <label class="px-input-group">
        <span>高 ({{ alignMultiple }}倍数)</span>
        <input
          v-model.number="form.height"
          type="number"
          class="m3-input"
          :min="256"
          :max="maxCustomPx"
          :step="alignMultiple"
        />
      </label>
    </div>
  </div>
</template>

<style scoped>
.res-picker {
  padding: 11px 12px;
  margin-bottom: 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
}

.res-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.field-label {
  font-size: 12.5px;
  font-weight: 600;
}

.px-badge {
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 600;
  color: var(--primary);
  background: var(--primary-soft-bg);
  padding: 2px 8px;
  border-radius: var(--radius-pill);
}

.tier-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
  margin-bottom: 8px;
}

.tier-btn {
  height: 29px;
  border-radius: 8px;
  border: 1px solid var(--border-light);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 600;
}

.tier-btn.active {
  background: var(--primary);
  border-color: var(--primary);
  color: #ffffff;
}

.ar-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}

.ar-chip {
  height: 28px;
  border-radius: 8px;
  border: 1px solid var(--border-light);
  background: var(--bg-surface);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
}

.ar-chip.active {
  border-color: var(--primary);
  background: var(--primary-soft-bg);
  color: var(--primary);
}

.custom-px-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.px-input-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11.5px;
  color: var(--text-muted);
}
</style>
