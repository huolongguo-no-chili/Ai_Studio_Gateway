<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useConnectionStore } from '@/stores/connection'
import type { LocalMediaEntry } from '@/types/gateway'

const props = withDefaults(
  defineProps<{
    acceptMime?: Record<string, string[]>
    multiple?: boolean
    allowUrl?: boolean
    label?: string
    urlPlaceholder?: string
    variant?: 'pill' | 'card'
    sub?: string
    placement?: 'up' | 'down'
  }>(),
  {
    multiple: false,
    allowUrl: true,
    label: '选择或拖入文件',
    urlPlaceholder: '粘贴 https:// 直链或 data:...;base64,...',
    variant: 'pill',
    sub: '',
    placement: 'up',
  },
)

const emit = defineEmits<{
  picked: [entries: LocalMediaEntry[]]
}>()

const dragging = ref(false)
const showUrlPopover = ref(false)
const urlDraft = ref('')
const wrapEl = ref<HTMLElement | null>(null)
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

function urlToEntry(raw: string): LocalMediaEntry {
  const trimmed = raw.trim()
  const isDataUri = trimmed.startsWith('data:')
  let displayName = '远程媒体引用'
  if (isDataUri) {
    const mime = trimmed.slice(5, trimmed.indexOf(';') > 5 ? trimmed.indexOf(';') : 20)
    displayName = `Base64 (${mime})`
  } else {
    try {
      const u = new URL(trimmed)
      const seg = u.pathname.split('/').filter(Boolean).pop()
      displayName = seg || u.hostname
    } catch {
      displayName = trimmed.slice(0, 28)
    }
  }
  return {
    id: `url_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
    urlRef: trimmed,
    name: displayName,
    previewUrl: isDataUri || /^https?:\/\//i.test(trimmed) ? trimmed : undefined,
  }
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
      conn.notify('可直接将文件拖入胶囊，或点击右侧「URL/Base64」填入链接', 'info')
    }
    return
  }
  if (props.allowUrl) {
    showUrlPopover.value = true
  }
  conn.notify('可直接将本地文件拖入胶囊，或在弹出框粘贴 URL / Base64', 'info')
}

function submitUrl(): void {
  const val = urlDraft.value.trim()
  if (!val) return
  if (!/^https?:\/\//i.test(val) && !val.startsWith('data:') && val.length < 32) {
    conn.notify('请输入有效的 http(s):// 链接或 Base64 载荷', 'warn')
    return
  }
  emit('picked', [urlToEntry(val)])
  urlDraft.value = ''
  showUrlPopover.value = false
}

function onDrop(e: DragEvent): void {
  dragging.value = false
  const list = e.dataTransfer?.files
  if (list && list.length) {
    const arr = props.multiple ? Array.from(list) : [list[0]]
    emit('picked', filesToEntries(arr))
    return
  }
  const uri = e.dataTransfer?.getData('text/uri-list') || e.dataTransfer?.getData('text/plain')
  if (uri && (/^https?:\/\//i.test(uri.trim()) || uri.trim().startsWith('data:'))) {
    emit('picked', [urlToEntry(uri)])
  }
}

function onPaste(e: ClipboardEvent): void {
  const list = e.clipboardData?.files
  if (list && list.length) {
    const arr = props.multiple ? Array.from(list) : [list[0]]
    emit('picked', filesToEntries(arr))
    return
  }
  const txt = e.clipboardData?.getData('text/plain')?.trim() || ''
  if (/^https?:\/\//i.test(txt) || txt.startsWith('data:')) {
    emit('picked', [urlToEntry(txt)])
  }
}

function onDocClick(e: MouseEvent): void {
  if (!showUrlPopover.value) return
  if (wrapEl.value && !wrapEl.value.contains(e.target as Node)) {
    showUrlPopover.value = false
  }
}

onMounted(() => document.addEventListener('mousedown', onDocClick))
onBeforeUnmount(() => document.removeEventListener('mousedown', onDocClick))
</script>

<template>
  <div ref="wrapEl" class="media-picker-group" :class="`variant-${variant}`">
    <div
      class="picker-drop-pill"
      :class="{ dragging }"
      tabindex="0"
      role="button"
      title="点击选择本地文件，或直接将文件拖入 / Ctrl+V 粘贴至此"
      @click="openPicker"
      @keydown.enter.prevent="openPicker"
      @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false"
      @drop.prevent="onDrop"
      @paste="onPaste"
    >
      <template v-if="variant === 'card'">
        <span class="upload-icon-circle" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
            <polyline points="14 2 14 8 20 8" />
            <line x1="12" y1="18" x2="12" y2="12" />
            <line x1="9" y1="15" x2="15" y2="15" />
          </svg>
        </span>
        <span class="upload-copy">
          <span class="upload-title">{{ label }}</span>
          <span v-if="sub" class="upload-sub">{{ sub }}</span>
        </span>
      </template>
      <span v-else class="picker-title">{{ label }}</span>
    </div>

    <button
      v-if="allowUrl"
      type="button"
      class="url-trigger-pill"
      :class="{ active: showUrlPopover }"
      title="填入 URL / Base64"
      aria-label="URL / Base64"
      @click.stop="showUrlPopover = !showUrlPopover"
    >
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M10 13a5 5 0 0 0 7.07 0l3-3a5 5 0 0 0-7.07-7.07l-1.5 1.5" />
        <path d="M14 11a5 5 0 0 0-7.07 0l-3 3a5 5 0 0 0 7.07 7.07l1.5-1.5" />
      </svg>
    </button>

    <!-- 绝对定位浮层：脱离文档流，绝不撑动输入区 1 像素（底部创作坞向上弹、顶部输入卡向下弹） -->
    <div v-if="showUrlPopover" class="url-popover" :class="`place-${placement}`" @click.stop>
      <input
        v-model="urlDraft"
        type="text"
        class="m3-input popover-input"
        :placeholder="urlPlaceholder"
        @keydown.enter.prevent="submitUrl"
      />
      <button type="button" class="btn-pill primary popover-ok" @click="submitUrl">
        确认填入
      </button>
    </div>
  </div>
</template>

<style scoped>
.media-picker-group {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.picker-drop-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 13px;
  border-radius: var(--radius-pill);
  border: 1px dashed #b8cce8;
  background: rgba(255, 255, 255, 0.88);
  cursor: pointer;
  user-select: none;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.picker-drop-pill:hover,
.picker-drop-pill.dragging {
  background: var(--primary-soft-bg);
  border-color: var(--primary);
}

.picker-title {
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
  white-space: nowrap;
  max-width: 210px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.picker-drop-pill:hover .picker-title,
.picker-drop-pill.dragging .picker-title {
  color: var(--primary);
}

.url-trigger-pill {
  width: 32px;
  height: 32px;
  padding: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  border-radius: 50%;
  border: 1px solid rgba(223, 229, 238, 0.9);
  background: rgba(255, 255, 255, 0.88);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  white-space: nowrap;
  transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
}

.url-trigger-pill:hover,
.url-trigger-pill.active {
  border-color: #bdd6fb;
  background: var(--primary-soft-bg);
  color: var(--primary);
}

.url-popover {
  position: absolute;
  left: 0;
  bottom: calc(100% + 10px);
  z-index: 60;
  width: 380px;
  max-width: 82vw;
  padding: 10px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-soft);
  background: var(--bg-page);
  box-shadow: 0 12px 32px rgba(15, 23, 42, 0.15), 0 0 0 1px rgba(15, 23, 42, 0.04);
  display: flex;
  align-items: center;
  gap: 8px;
}

.popover-input {
  flex: 1;
  min-width: 0;
  height: 34px;
}

.popover-ok {
  height: 34px;
  padding: 0 14px;
}

.url-popover.place-down {
  top: calc(100% + 10px);
  bottom: auto;
  left: auto;
  right: 0;
}

/* 大卡片变体：老版音视频置顶拖拽上传卡 */
.media-picker-group.variant-card {
  display: flex;
  width: 100%;
  gap: 10px;
}

.variant-card .picker-drop-pill {
  flex: 1;
  min-width: 0;
  height: auto;
  justify-content: flex-start;
  gap: 14px;
  padding: 14px 16px;
  border-radius: var(--radius-md);
  border: 1.5px dashed #c4d0e0;
  background: var(--bg-page);
}

.variant-card .picker-drop-pill:hover,
.variant-card .picker-drop-pill.dragging {
  border-color: var(--primary);
  background: var(--primary-soft-bg);
}

.upload-icon-circle {
  width: 42px;
  height: 42px;
  border-radius: 12px;
  background: var(--primary-soft-bg);
  color: var(--primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.upload-copy {
  display: flex;
  flex-direction: column;
  min-width: 0;
  text-align: left;
}

.upload-title {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-main);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.upload-sub {
  margin-top: 2px;
  font-size: 12px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.variant-card .url-trigger-pill {
  width: 40px;
  height: 40px;
  align-self: center;
}
</style>
