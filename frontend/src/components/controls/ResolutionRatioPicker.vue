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

function ratioFrameStyle(ar: string): Record<string, string> {
  const parts = ar.split(':').map((n) => Number(n))
  const rw = parts[0] && parts[0] > 0 ? parts[0] : 1
  const rh = parts[1] && parts[1] > 0 ? parts[1] : 1
  const maxBox = 20
  let w = maxBox
  let h = maxBox
  if (rw >= rh) {
    w = maxBox
    h = Math.max(9, Math.round((maxBox * rh) / rw))
  } else {
    h = maxBox
    w = Math.max(9, Math.round((maxBox * rw) / rh))
  }
  return { width: `${w}px`, height: `${h}px` }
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
        <span class="ratio-frame-slot">
          <span class="ratio-frame" :style="ratioFrameStyle(ar)"></span>
        </span>
        <span class="ratio-label">{{ ar }}</span>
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
  padding-bottom: 18px;
  margin-bottom: 18px;
  border-bottom: 1px solid var(--border-soft);
}

.res-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.field-label {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text-main);
}

.px-badge {
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  font-size: 12px;
  font-weight: 500;
  color: var(--primary);
  background: var(--primary-soft-bg);
  padding: 2px 10px;
  border-radius: var(--radius-pill);
}

.tier-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 10px;
}

.tier-btn {
  height: 36px;
  padding: 0 8px;
  border-radius: 12px;
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
}

.tier-btn:hover {
  background: var(--bg-panel);
  border-color: #c2d7f8;
  color: var(--text-main);
}

.tier-btn.active {
  background: var(--primary-soft-bg);
  border-color: var(--primary);
  color: var(--accent-on-soft);
  font-weight: 600;
}

.ar-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 7px;
}

.ar-chip {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 9px 6px 8px;
  border-radius: 12px;
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
  color: var(--text-secondary);
  transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
}

.ar-chip:hover {
  background: var(--bg-panel);
  border-color: #c2d7f8;
}

.ar-chip.active {
  border-color: var(--primary);
  background: var(--primary-soft-bg);
}

.ratio-frame-slot {
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.ratio-frame {
  display: block;
  border: 1.6px solid #8a97aa;
  border-radius: 2.5px;
  transition: border-color 0.14s ease, background-color 0.14s ease;
}

.ar-chip.active .ratio-frame {
  border-color: var(--primary);
  background: rgba(26, 115, 232, 0.12);
}

.ratio-label {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
}

.ar-chip.active .ratio-label {
  color: var(--accent-on-soft);
}

.custom-px-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.px-input-group {
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12px;
  color: var(--text-muted);
}
</style>
