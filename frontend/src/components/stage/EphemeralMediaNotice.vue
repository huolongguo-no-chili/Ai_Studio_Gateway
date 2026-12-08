<script setup lang="ts">
defineProps<{
  mediaFiles?: string[]
}>()
</script>

<template>
  <div class="ephemeral-notice">
    <div class="notice-badge">临时媒体会话已释放</div>
    <p class="notice-desc">
      当前媒体仅在当次算力会话内提供预览与下载，任务参数与执行记录已永久保留。
    </p>
    <div v-if="mediaFiles && mediaFiles.length" class="notice-files">
      <code v-for="f in mediaFiles" :key="f" class="file-chip">{{ f }}</code>
    </div>
  </div>
</template>

<style scoped>
.ephemeral-notice {
  padding: 18px 20px;
  border-radius: var(--radius-lg);
  border: 1px dashed #c8d3e3;
  background: var(--bg-subtle);
  color: var(--text-secondary);
}

.notice-badge {
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  background: var(--warn-bg);
  color: var(--warn);
  font-size: 12px;
  font-weight: 500;
  margin-bottom: 10px;
}

.notice-desc {
  margin: 0;
  font-size: 13px;
  line-height: 1.65;
}

.notice-files {
  margin-top: 10px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-muted);
}

.file-chip {
  padding: 3px 8px;
  border-radius: 8px;
  background: var(--bg-panel);
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--text-main);
}
</style>
