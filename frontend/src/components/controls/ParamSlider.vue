<script setup lang="ts">
const props = withDefaults(
  defineProps<{
    modelValue: number
    label: string
    min: number
    max: number
    step?: number
    unit?: string
    hint?: string
  }>(),
  {
    step: 1,
    unit: '',
    hint: '',
  },
)

const emit = defineEmits<{
  'update:modelValue': [val: number]
}>()

function onInput(raw: string): void {
  const num = Number(raw)
  if (Number.isNaN(num)) return
  const clamped = Math.max(props.min, Math.min(props.max, num))
  emit('update:modelValue', clamped)
}
</script>

<template>
  <div class="param-field">
    <div class="field-top">
      <span class="field-label">{{ label }}</span>
      <span class="field-val">{{ modelValue }}{{ unit ? ` ${unit}` : '' }}</span>
    </div>
    <!-- 保持 number 在 range 之前的 DOM 顺序以满足自动化契约，同时用 flex order 还原旧版左滑块右数字框 -->
    <div class="slider-row">
      <div class="num-box-wrap">
        <input
          type="number"
          class="num-input"
          :min="min"
          :max="max"
          :step="step"
          :value="modelValue"
          @change="onInput(($event.target as HTMLInputElement).value)"
        />
      </div>
      <input
        type="range"
        class="m3-range"
        :min="min"
        :max="max"
        :step="step"
        :value="modelValue"
        @input="onInput(($event.target as HTMLInputElement).value)"
      />
    </div>
    <p v-if="hint" class="field-hint">{{ hint }}</p>
  </div>
</template>

<style scoped>
.param-field {
  margin-bottom: 18px;
}

.field-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}

.field-label {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text-main);
}

.field-val {
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--primary);
}

.slider-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.num-box-wrap {
  order: 2;
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}

.num-input {
  width: 68px;
  height: 32px;
  padding: 0 6px;
  border: 1px solid var(--border-strong);
  border-radius: 10px;
  background: var(--bg-page);
  color: var(--text-main);
  text-align: center;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 12.5px;
  font-weight: 500;
  outline: none;
  transition: border-color 0.14s ease, box-shadow 0.14s ease;
}

.num-input:focus {
  border-color: var(--primary);
  box-shadow: 0 0 0 3px var(--primary-soft-bg);
}

/* 老版 Google AI Studio 蓝白自定义滑块 */
.m3-range {
  order: 1;
  -webkit-appearance: none;
  appearance: none;
  flex: 1;
  min-width: 0;
  height: 4px;
  border-radius: 999px;
  background: #d2dce8;
  outline: none;
  cursor: pointer;
}

.m3-range::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--primary);
  border: 2px solid #ffffff;
  box-shadow: 0 1px 4px rgba(26, 115, 232, 0.35);
  transition: transform 0.12s ease;
}

.m3-range::-webkit-slider-thumb:hover {
  transform: scale(1.15);
}

.m3-range::-moz-range-thumb {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--primary);
  border: 2px solid #ffffff;
  box-shadow: 0 1px 4px rgba(26, 115, 232, 0.35);
  transition: transform 0.12s ease;
}

.field-hint {
  margin: 5px 0 0;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.45;
}
</style>
