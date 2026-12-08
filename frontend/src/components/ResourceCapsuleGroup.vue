<script setup lang="ts">
import { computed, ref } from 'vue'
import { useResourcesStore } from '@/stores/resources'
import type { ModelId } from '@/types/gateway'

const props = defineProps<{
  modelId: ModelId
  compact?: boolean
}>()

const resStore = useResourcesStore()
const hoverSlot = ref<'disk' | 'ram' | 'vram' | null>(null)

const model = computed(() => resStore.getModelStatus(props.modelId))
const diskSync = computed(() => resStore.getDiskSync(props.modelId))
const resOp = computed(() => resStore.health?.resource_op || null)

const isSyncingDisk = computed(() => diskSync.value?.status === 'running')
const isClearingDisk = computed(() => Boolean(resStore.clearingModel[props.modelId]))
const diskPct = computed(() => {
  if (!isSyncingDisk.value) return 0
  return Math.max(4, Math.min(100, Math.round(diskSync.value?.progress_pct || 0)))
})

const isLoadedAnywhere = computed(() => Boolean(model.value?.in_ram || model.value?.in_vram))
const canClearDisk = computed(
  () =>
    Boolean(model.value?.local_disk_ready) &&
    !isLoadedAnywhere.value &&
    !isSyncingDisk.value &&
    !isClearingDisk.value,
)

const activeOpForThis = computed(() => {
  const op = resOp.value
  if (!op || op.status !== 'running') return null
  if (op.model === props.modelId || !op.model) return op
  return null
})

const globalResourceBusy = computed(() => resStore.isAnyResourceOpRunning())

const ramRunning = computed(() => {
  const act = activeOpForThis.value?.action
  return act === 'preload_ram' || act === 'unload_ram'
})
const vramRunning = computed(() => {
  const act = activeOpForThis.value?.action
  return act === 'preload_vram' || act === 'unload_vram'
})

const opPct = computed(() => {
  const p = activeOpForThis.value?.progress_pct
  if (typeof p === 'number' && p >= 0) return Math.max(6, Math.min(100, Math.round(p)))
  return 35
})

// 第 1 槽：本地 SSD 磁盘文案与点击
const diskLabel = computed(() => {
  if (isClearingDisk.value) return '清理中...'
  if (isSyncingDisk.value) return `拉取 ${diskPct.value}%`
  if (model.value?.local_disk_ready) {
    if (hoverSlot.value === 'disk' && canClearDisk.value) {
      return '删除缓存'
    }
    return '已落盘'
  }
  if (diskSync.value?.status === 'failed') return '重试拉盘'
  return '拉取磁盘'
})

const diskTitle = computed(() => {
  if (isSyncingDisk.value) {
    const spd = diskSync.value?.speed_mb_s ? `${diskSync.value.speed_mb_s.toFixed(1)} MB/s` : '校验中'
    const eta =
      typeof diskSync.value?.eta_sec === 'number' ? ` · 预计剩余 ${Math.ceil(diskSync.value.eta_sec)}s` : ''
    return `正在拉取至本地高速 SSD (${spd}${eta})，进行中锁定不可取消`
  }
  if (model.value?.local_disk_ready) {
    if (isLoadedAnywhere.value) {
      return '已落盘本地 SSD（模型当前驻留内存/显存，卸下内存后可悬浮删除缓存）'
    }
    return `本地 SSD 已就绪 (${model.value.local_cached_gb.toFixed(1)} GB)，点击删除本地缓存`
  }
  return '从 Google Drive 云盘 4 并发拉取至本地高速 SSD'
})

const diskDisabled = computed(() => {
  if (isSyncingDisk.value || isClearingDisk.value) return true
  if (model.value?.local_disk_ready) {
    return !canClearDisk.value
  }
  return globalResourceBusy.value
})

function onDiskClick(): void {
  if (diskDisabled.value) return
  if (model.value?.local_disk_ready) {
    if (canClearDisk.value) {
      void resStore.clearDisk(props.modelId)
    }
    return
  }
  void resStore.syncDisk(props.modelId)
}

// 第 2 槽：系统内存 RAM
const ramLabel = computed(() => {
  if (ramRunning.value) {
    const act = activeOpForThis.value?.action
    return act === 'unload_ram' ? '卸载中...' : `入驻 ${opPct.value}%`
  }
  if (model.value?.in_vram) return '内存底座'
  if (model.value?.in_ram) {
    return hoverSlot.value === 'ram' && !globalResourceBusy.value ? '卸载内存' : '已在内存'
  }
  return '入驻内存'
})

const ramTitle = computed(() => {
  if (!model.value?.local_disk_ready) return '请先完成第 1 步：拉取到本地高速 SSD'
  if (model.value?.in_vram) return '模型当前已在 GPU 显存中，请先点击右侧胶囊退回内存'
  if (model.value?.in_ram) return '模型已常驻系统内存 (0 显存占用)，点击从系统内存卸载'
  return `从本地 SSD 加载至系统内存 RAM (约需 ${model.value?.ram_hint_gb || 0} GB)`
})

const ramDisabled = computed(() => {
  if (ramRunning.value || vramRunning.value || globalResourceBusy.value || isSyncingDisk.value) return true
  if (!model.value?.local_disk_ready) return true
  if (model.value?.in_vram) return true
  return false
})

function onRamClick(): void {
  if (ramDisabled.value) return
  if (model.value?.in_ram) {
    void resStore.unloadRam(props.modelId)
  } else {
    void resStore.loadRam(props.modelId)
  }
}

// 第 3 槽：GPU 显存 VRAM
const isManagedVram = computed(() => {
  const detail = model.value?.device_detail || ''
  return Boolean(model.value?.in_vram && (detail.includes('managed') || detail.includes('offload')))
})

const vramLabel = computed(() => {
  if (vramRunning.value) {
    const act = activeOpForThis.value?.action
    return act === 'unload_vram' ? '退回中...' : `加载 ${opPct.value}%`
  }
  if (model.value?.in_vram) {
    if (hoverSlot.value === 'vram' && !globalResourceBusy.value) {
      return '退回内存'
    }
    return isManagedVram.value ? '受管显存' : '显存就绪'
  }
  return '加载显存'
})

const vramTitle = computed(() => {
  if (model.value?.in_vram) {
    const detail = model.value.device_detail
    const prefix = isManagedVram.value ? `受管显存激活态 (${detail})` : '全量 CUDA 显存驻留已就绪'
    return `${prefix}，点击安全撤回系统内存 RAM 保留`
  }
  if (!model.value?.in_ram) {
    return '严禁跳过系统内存直进显存，请先点击「入驻内存」'
  }
  return `从系统内存推入 GPU 显存激活推理 (约需 ${model.value?.vram_hint_gb || 0} GB)`
})

const vramDisabled = computed(() => {
  if (vramRunning.value || ramRunning.value || globalResourceBusy.value || isSyncingDisk.value) return true
  if (model.value?.in_vram) return false
  return !model.value?.in_ram
})

function onVramClick(): void {
  if (vramDisabled.value) return
  if (model.value?.in_vram) {
    void resStore.unloadVram(props.modelId, true)
  } else {
    void resStore.loadVram(props.modelId)
  }
}
</script>

<template>
  <div
    class="capsule-group"
    :class="{ compact: compact }"
    data-testid="resource-capsule-group"
  >
    <!-- 槽位 1：本地高速 SSD（绿色已落盘 + 悬浮变红删除缓存；拉取中渐变填充且锁定禁取消） -->
    <button
      type="button"
      class="res-capsule slot-disk"
      :class="{
        'is-disk-ready': model?.local_disk_ready && !isSyncingDisk && !isClearingDisk,
        'can-hover-delete': canClearDisk,
        'is-progress': isSyncingDisk || isClearingDisk,
        'is-failed': diskSync?.status === 'failed' && !model?.local_disk_ready,
      }"
      :style="isSyncingDisk ? { '--pct': `${diskPct}%` } : undefined"
      :disabled="diskDisabled"
      :title="diskTitle"
      @mouseenter="hoverSlot = 'disk'"
      @mouseleave="hoverSlot = null"
      @click.stop="onDiskClick"
    >
      <span class="cap-label">{{ diskLabel }}</span>
    </button>

    <!-- 槽位 2：系统内存 RAM -->
    <button
      type="button"
      class="res-capsule slot-ram"
      :class="{
        'is-ram-ready': model?.in_ram && !model?.in_vram && !ramRunning,
        'is-ram-base': model?.in_vram && !ramRunning,
        'is-progress': ramRunning,
      }"
      :style="ramRunning ? { '--pct': `${opPct}%` } : undefined"
      :disabled="ramDisabled"
      :title="ramTitle"
      @mouseenter="hoverSlot = 'ram'"
      @mouseleave="hoverSlot = null"
      @click.stop="onRamClick"
    >
      <span class="cap-label">{{ ramLabel }}</span>
    </button>

    <!-- 槽位 3：GPU 显存 VRAM -->
    <button
      type="button"
      class="res-capsule slot-vram"
      :class="{
        'is-vram-ready': model?.in_vram && !vramRunning,
        'is-vram-primed': model?.in_ram && !model?.in_vram && !vramRunning,
        'is-progress': vramRunning,
      }"
      :style="vramRunning ? { '--pct': `${opPct}%` } : undefined"
      :disabled="vramDisabled"
      :title="vramTitle"
      @mouseenter="hoverSlot = 'vram'"
      @mouseleave="hoverSlot = null"
      @click.stop="onVramClick"
    >
      <span class="cap-label">{{ vramLabel }}</span>
    </button>
  </div>
</template>

<style scoped>
/* 固定三列等宽单行，0px 换行、0px 尺寸跳变 */
.capsule-group {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
  width: 100%;
  height: 32px;
  align-items: center;
  flex-shrink: 0;
}

.capsule-group.compact {
  width: 318px;
}

.res-capsule {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 32px;
  padding: 0 8px;
  border-radius: 999px;
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition: background-color 0.16s ease, color 0.16s ease, border-color 0.16s ease;
}

.cap-label {
  position: relative;
  z-index: 1;
  overflow: hidden;
  text-overflow: ellipsis;
}

.res-capsule:hover:not(:disabled) {
  background: #e8eef8;
  border-color: #b7c6e0;
  color: var(--primary);
}

.res-capsule:disabled {
  opacity: 0.52;
}

/* 进行中原位进度条：锁定尺寸不可取消，不褪色保证可读性 */
.res-capsule.is-progress {
  opacity: 1 !important;
  border-color: #9ec0f8;
  color: var(--primary-hover);
  background: linear-gradient(
    90deg,
    #cfe1fc 0%,
    #cfe1fc var(--pct, 35%),
    #eff4fc var(--pct, 35%),
    #eff4fc 100%
  );
}

/* 第 1 槽：已落盘默认绿色，悬浮且允许清理时原位平滑变红删除 */
.res-capsule.is-disk-ready {
  opacity: 1;
  background: var(--ok-bg);
  border-color: var(--ok-border);
  color: var(--ok);
}

.res-capsule.is-disk-ready.can-hover-delete:hover:not(:disabled) {
  background: var(--danger);
  border-color: var(--danger);
  color: #ffffff;
}

.res-capsule.is-failed {
  background: var(--danger-bg);
  border-color: var(--danger-border);
  color: var(--danger);
}

/* 第 2 槽：已在内存 */
.res-capsule.is-ram-ready {
  background: var(--primary-soft-bg);
  border-color: #b8d1fa;
  color: var(--primary);
}

.res-capsule.is-ram-ready:hover:not(:disabled) {
  background: var(--warn-bg);
  border-color: var(--warn-border);
  color: var(--warn);
}

.res-capsule.is-ram-base {
  opacity: 0.85;
  background: #eef3fb;
  border-color: #cddbf3;
  color: #3b5998;
}

/* 第 3 槽：可推入显存 & 已在显存 */
.res-capsule.is-vram-primed {
  background: #ffffff;
  border-color: #9bbef8;
  color: var(--primary);
}

.res-capsule.is-vram-ready {
  background: var(--primary);
  border-color: var(--primary);
  color: #ffffff;
}

.res-capsule.is-vram-ready:hover:not(:disabled) {
  background: #1557b0;
  border-color: #1557b0;
  color: #ffffff;
}
</style>
