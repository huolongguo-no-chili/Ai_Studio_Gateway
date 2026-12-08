<script setup lang="ts">
import type { ParamControlDef } from '@/specs/models'
import type { ModelId } from '@/types/gateway'
import ParamChips from './ParamChips.vue'
import ParamSlider from './ParamSlider.vue'
import ParamSwitch from './ParamSwitch.vue'
import ResolutionRatioPicker from './ResolutionRatioPicker.vue'

defineProps<{
  modelId: ModelId
  controls: ParamControlDef[]
  form: Record<string, unknown>
}>()
</script>

<template>
  <div class="schema-param-list">
    <template v-for="ctrl in controls" :key="ctrl.key">
      <ResolutionRatioPicker
        v-if="ctrl.kind === 'resolution_ratio'"
        :model-id="modelId"
        :form="form"
        :resolutions="ctrl.resolutions || []"
        :aspect-ratios="ctrl.aspectRatios || []"
        :align-multiple="ctrl.alignMultiple || 16"
        :max-custom-px="ctrl.maxCustomPx || 2048"
      />

      <ParamChips
        v-else-if="ctrl.kind === 'chips' || ctrl.kind === 'select'"
        :model-value="String(form[ctrl.key] ?? '')"
        :label="ctrl.label"
        :options="ctrl.options || []"
        :as-select="ctrl.kind === 'select'"
        :hint="ctrl.hint"
        @update:model-value="
          form[ctrl.key] =
            typeof form[ctrl.key] === 'number' ? Number($event) : $event
        "
      />

      <ParamSlider
        v-else-if="ctrl.kind === 'slider'"
        :model-value="Number(form[ctrl.key] ?? ctrl.min ?? 0)"
        :label="ctrl.label"
        :min="ctrl.min ?? 0"
        :max="ctrl.max ?? 100"
        :step="ctrl.step ?? 1"
        :unit="ctrl.unit"
        :hint="ctrl.hint"
        @update:model-value="form[ctrl.key] = $event"
      />

      <ParamSwitch
        v-else-if="ctrl.kind === 'switch'"
        :model-value="Boolean(form[ctrl.key])"
        :label="ctrl.label"
        :hint="ctrl.hint"
        @update:model-value="form[ctrl.key] = $event"
      />

      <div v-else-if="ctrl.kind === 'text'" class="param-field">
        <label class="field-label" :for="`fld_${modelId}_${ctrl.key}`">{{ ctrl.label }}</label>
        <textarea
          v-if="ctrl.multiline"
          :id="`fld_${modelId}_${ctrl.key}`"
          v-model="form[ctrl.key] as string"
          class="m3-textarea"
          :rows="ctrl.rows || 3"
          :placeholder="ctrl.placeholder || ''"
        ></textarea>
        <input
          v-else
          :id="`fld_${modelId}_${ctrl.key}`"
          v-model="form[ctrl.key] as string"
          :min="ctrl.min"
          :max="ctrl.max"
          :step="ctrl.step"
          :type="ctrl.numeric ? 'number' : 'text'"
          class="m3-input"
          :placeholder="ctrl.placeholder || ''"
        />
        <p v-if="ctrl.hint" class="field-hint">{{ ctrl.hint }}</p>
      </div>
    </template>
  </div>
</template>

<style scoped>
.schema-param-list {
  display: block;
}

.param-field {
  margin-bottom: 18px;
}

.field-label {
  display: block;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text-main);
  margin-bottom: 7px;
}

.field-hint {
  margin: 5px 0 0;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.45;
}
</style>
