<script setup lang="ts">
defineProps<{
  modelValue: boolean
  label: string
  hint?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [val: boolean]
}>()
</script>

<template>
  <div class="switch-row" @click="emit('update:modelValue', !modelValue)">
    <div class="switch-texts">
      <div class="switch-label">{{ label }}</div>
      <div v-if="hint" class="switch-hint">{{ hint }}</div>
    </div>
    <button
      type="button"
      role="switch"
      :aria-checked="modelValue"
      class="m3-switch"
      :class="{ on: modelValue }"
      @click.stop="emit('update:modelValue', !modelValue)"
    >
      <span class="switch-thumb"></span>
    </button>
  </div>
</template>

<style scoped>
.switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 11px;
  margin-bottom: 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  cursor: pointer;
}

.switch-texts {
  min-width: 0;
}

.switch-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-main);
}

.switch-hint {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-muted);
  line-height: 1.4;
}

.m3-switch {
  position: relative;
  width: 40px;
  height: 22px;
  border-radius: 999px;
  background: #cbd5e1;
  flex-shrink: 0;
  transition: background-color 0.16s ease;
}

.m3-switch.on {
  background: var(--primary);
}

.switch-thumb {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #ffffff;
  transition: transform 0.16s ease;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
}

.m3-switch.on .switch-thumb {
  transform: translateX(18px);
}
</style>
