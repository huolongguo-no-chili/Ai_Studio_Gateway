<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { RouterView } from 'vue-router'
import AuthConnectionModal from '@/components/AuthConnectionModal.vue'
import TaskDetailModal from '@/components/TaskDetailModal.vue'
import AppShell from '@/layouts/AppShell.vue'
import { useResourcesStore } from '@/stores/resources'
import { useWorkspaceStore } from '@/stores/workspace'

const resStore = useResourcesStore()
const wsStore = useWorkspaceStore()

onMounted(() => {
  resStore.startPolling()
  void wsStore.recoverActiveTasks()
})

onBeforeUnmount(() => {
  resStore.stopPolling()
})
</script>

<template>
  <AppShell>
    <RouterView />
  </AppShell>
  <TaskDetailModal />
  <AuthConnectionModal />
</template>
