<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import AudioStage from '@/components/stages/AudioStage.vue'
import TranslateStage from '@/components/stages/TranslateStage.vue'
import VisualStage from '@/components/stages/VisualStage.vue'
import UnifiedWorkspaceShell from '@/layouts/UnifiedWorkspaceShell.vue'
import { MODEL_SPECS } from '@/specs/models'
import type { ModelId } from '@/types/gateway'

const route = useRoute()
const modelId = computed(() => String(route.params.modelId || 'minimax_h3') as ModelId)
const stageKind = computed(() => MODEL_SPECS[modelId.value]?.stageKind || 'visual')
</script>

<template>
  <UnifiedWorkspaceShell :model-id="modelId">
    <VisualStage
      v-if="stageKind === 'visual'"
      :model-id="modelId as 'minimax_h3' | 'flux3_klein'"
    />
    <TranslateStage v-else-if="stageKind === 'translate'" />
    <AudioStage
      v-else
      :model-id="modelId as 'qwen3_asr' | 'qwen3_aligner' | 'bs_roformer'"
    />
  </UnifiedWorkspaceShell>
</template>
