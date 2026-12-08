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
        <span v-if="unit" class="num-unit">{{ unit }}</span>
      </div>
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
    <p v-if="hint" class="field-hint">{{ hint }}</p>
  </div>
</template>

<style scoped>
.param-field {
  margin-bottom: 14px;
}

.field-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}

.field-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-main);
}

.num-box-wrap {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.num-input {
  width: 72px;
  height: 26px;
  padding: 0 7px;
  border: 1px solid var(--border-light);
  border-radius: 6px;
  background: var(--bg-surface);
  text-align: right;
  font-family: var(--font-mono);
  font-size: 12px;
}

.num-unit {
  font-size: 11.5px;
  color: var(--text-muted);
}

.m3-range {
  width: 100%;
  accent-color: var(--primary);
  cursor: pointer;
}

.field-hint {
  margin: 4px 0 0;
  font-size: 11.5px;
  color: var(--text-muted);
}
</style>
