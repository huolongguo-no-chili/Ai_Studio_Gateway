<script setup lang="ts">
import type { SelectOption } from '@/specs/models'

defineProps<{
  modelValue: string | number
  label: string
  options: SelectOption[]
  asSelect?: boolean
  hint?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [val: string]
}>()
</script>

<template>
  <div class="param-field">
    <div class="field-label">{{ label }}</div>
    <select
      v-if="asSelect"
      class="m3-select"
      :value="String(modelValue ?? '')"
      @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
    >
      <option v-for="opt in options" :key="opt.value" :value="opt.value">
        {{ opt.label }}
      </option>
    </select>
    <div v-else class="chips-grid">
      <button
        v-for="opt in options"
        :key="opt.value"
        type="button"
        class="chip-opt"
        :class="{ active: String(modelValue) === opt.value }"
        @click="emit('update:modelValue', opt.value)"
      >
        {{ opt.label }}
      </button>
    </div>
    <p v-if="hint" class="field-hint">{{ hint }}</p>
  </div>
</template>

<style scoped>
.param-field {
  margin-bottom: 18px;
}

.field-label {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text-main);
  margin-bottom: 7px;
}

.chips-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.chip-opt {
  height: 32px;
  padding: 0 13px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
}

.chip-opt:hover {
  background: var(--bg-panel);
  color: var(--text-main);
}

.chip-opt.active {
  background: var(--primary-soft);
  border-color: transparent;
  color: var(--accent-on-soft);
  font-weight: 500;
}

.field-hint {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.45;
}
</style>
