<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import UnifiedWorkspaceShell from '@/components/layout/UnifiedWorkspaceShell.vue'
import AudioStage from '@/components/stage/AudioStage.vue'
import TranslateStage from '@/components/stage/TranslateStage.vue'
import VisualStage from '@/components/stage/VisualStage.vue'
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
