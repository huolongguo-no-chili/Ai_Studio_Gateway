<script setup lang="ts">
import { ref } from 'vue'
import { useConnectionStore } from '@/stores/connection'
import type { LocalMediaEntry } from '@/types/gateway'

const props = withDefaults(
  defineProps<{
    acceptMime?: Record<string, string[]>
    multiple?: boolean
    label?: string
    subLabel?: string
    compact?: boolean
  }>(),
  {
    multiple: false,
    label: '选择本地媒体文件',
    subLabel: '支持拖入文件或剪贴板粘贴',
    compact: false,
  },
)

const emit = defineEmits<{
  picked: [entries: LocalMediaEntry[]]
}>()

const dragging = ref(false)
const conn = useConnectionStore()

function filesToEntries(files: File[]): LocalMediaEntry[] {
  return files.map((file, idx) => ({
    id: `local_${Date.now()}_${idx}_${Math.random().toString(36).slice(2, 6)}`,
    file,
    name: file.name,
    sizeBytes: file.size,
    mimeType: file.type,
    previewUrl:
      file.type.startsWith('image/') || file.type.startsWith('audio/') || file.type.startsWith('video/')
        ? URL.createObjectURL(file)
        : undefined,
  }))
}

async function openPicker(): Promise<void> {
  if (typeof window.showOpenFilePicker === 'function') {
    try {
      const handles = await window.showOpenFilePicker({
        multiple: props.multiple,
        types: props.acceptMime
          ? [{ description: '媒体文件', accept: props.acceptMime }]
          : undefined,
      })
      const files = await Promise.all(handles.map((h) => h.getFile()))
      if (files.length) {
        emit('picked', filesToEntries(files))
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      conn.notify('打开文件选择器失败，可直接将文件拖入此区域', 'warn')
    }
    return
  }
  conn.notify('当前浏览器环境未启用 File System Access API，请直接将文件拖入框内或填写 URL', 'info')
}

function onDrop(e: DragEvent): void {
  dragging.value = false
  const list = e.dataTransfer?.files
  if (!list || !list.length) return
  const arr = props.multiple ? Array.from(list) : [list[0]]
  emit('picked', filesToEntries(arr))
}

function onPaste(e: ClipboardEvent): void {
  const list = e.clipboardData?.files
  if (!list || !list.length) return
  const arr = props.multiple ? Array.from(list) : [list[0]]
  emit('picked', filesToEntries(arr))
}
</script>

<template>
  <div
    class="media-picker"
    :class="{ compact, dragging }"
    tabindex="0"
    role="button"
    @click="openPicker"
    @keydown.enter.prevent="openPicker"
    @dragover.prevent="dragging = true"
    @dragleave.prevent="dragging = false"
    @drop.prevent="onDrop"
    @paste="onPaste"
  >
    <span class="picker-title">{{ label }}</span>
    <span v-if="!compact && subLabel" class="picker-sub">{{ subLabel }}</span>
  </div>
</template>

<style scoped>
.media-picker {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  border: 1.5px dashed #b9c8e2;
  background: var(--bg-subtle);
  cursor: pointer;
  user-select: none;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.media-picker.compact {
  flex-direction: row;
  height: 32px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  border-style: solid;
}

.media-picker:hover,
.media-picker.dragging {
  background: var(--primary-soft-bg);
  border-color: var(--primary);
}

.picker-title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--primary);
}

.picker-sub {
  font-size: 11.5px;
  color: var(--text-muted);
}
</style>
