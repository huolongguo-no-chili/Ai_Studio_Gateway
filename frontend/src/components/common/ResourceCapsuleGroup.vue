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

const isSyncingDisk = computed(() => resStore.isDiskSyncRunning(props.modelId))
const isClearingDisk = computed(() => Boolean(resStore.clearingModel[props.modelId]))
const isDiskFailed = computed(
  () => !model.value?.local_disk_ready && diskSync.value?.status === 'failed',
)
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
  return 38
})

/**
 * 解析物理探针回报的 device_bytes（CPU / CUDA 权重字节分布），用于 L4 受管显存与驻留核验悬浮展示。
 */
const deviceDistributionSummary = computed(() => {
  const ev = model.value?.evidence
  if (!ev || typeof ev !== 'object') return ''
  const rawBytes = (ev as Record<string, unknown>).device_bytes
  if (!rawBytes || typeof rawBytes !== 'object') return ''
  let cudaBytes = 0
  let cpuBytes = 0
  for (const [dev, val] of Object.entries(rawBytes as Record<string, unknown>)) {
    const num = Number(val || 0)
    if (!Number.isFinite(num) || num <= 0) continue
    if (dev.startsWith('cuda')) cudaBytes += num
    else if (dev === 'cpu') cpuBytes += num
  }
  const parts: string[] = []
  const gib = 1024 ** 3
  if (cudaBytes > 0) parts.push(`CUDA ${(cudaBytes / gib).toFixed(2)} GiB`)
  if (cpuBytes > 0) parts.push(`CPU ${(cpuBytes / gib).toFixed(2)} GiB`)
  const managedAct = Number((ev as Record<string, unknown>).managed_activation_bytes || 0)
  if (managedAct > 0) parts.push(`激活工作集 ${(managedAct / gib).toFixed(2)} GiB`)
  return parts.length ? `物理权重分布: ${parts.join(' / ')}` : ''
})

// 槽位 1：本地磁盘 SSD
const diskLabel = computed(() => {
  if (isClearingDisk.value) return '清理中...'
  if (isSyncingDisk.value) return `拉取 ${diskPct.value}%`
  if (model.value?.local_disk_ready) {
    if (hoverSlot.value === 'disk' && canClearDisk.value) {
      return '删除缓存'
    }
    return '已落盘'
  }
  return '拉取磁盘'
})

const diskTitle = computed(() => {
  if (isSyncingDisk.value) {
    const spd = diskSync.value?.speed_mb_s ? `${diskSync.value.speed_mb_s.toFixed(1)} MB/s` : '校验中'
    const eta =
      typeof diskSync.value?.eta_sec === 'number' ? ` · 预计剩余 ${Math.ceil(diskSync.value.eta_sec)}s` : ''
    return `正在拉取至本地高速 SSD (${spd}${eta})，进行中锁定不可中途取消`
  }
  if (model.value?.local_disk_ready) {
    if (isLoadedAnywhere.value) {
      return '已落盘本地 SSD（模型当前驻留内存/显存，卸下内存后可悬浮变红清理缓存）'
    }
    return `本地 SSD 已就绪 (${model.value.local_cached_gb.toFixed(1)} GB)，点击清理本地缓存`
  }
  if (isDiskFailed.value) {
    const reason = diskSync.value?.error || diskSync.value?.message || '传输中断'
    return `上次拉取未完成：${reason}（点击直接重新拉取）`
  }
  return '从 Google Drive 云盘 4 并发流式拉取至本地高速 SSD'
})

const diskDisabled = computed(() => {
  if (isSyncingDisk.value || isClearingDisk.value) return true
  if (model.value?.local_disk_ready) return !canClearDisk.value
  return globalResourceBusy.value
})

function onDiskClick(): void {
  if (diskDisabled.value) return
  if (model.value?.local_disk_ready) {
    if (canClearDisk.value) void resStore.clearDisk(props.modelId)
    return
  }
  void resStore.syncDisk(props.modelId)
}

// 槽位 2：系统内存 RAM
const ramLabel = computed(() => {
  if (ramRunning.value) {
    const act = activeOpForThis.value?.action
    if (act === 'unload_ram') return '卸载中...'
    return typeof activeOpForThis.value?.progress_pct === 'number' ? `入驻 ${opPct.value}%` : '入驻中...'
  }
  if (model.value?.in_vram) return '内存底座'
  if (model.value?.in_ram) {
    return hoverSlot.value === 'ram' && !globalResourceBusy.value ? '卸载内存' : '已在内存'
  }
  return '入驻内存'
})

const ramTitle = computed(() => {
  if (!model.value?.local_disk_ready) return '请先完成槽位 1：拉取到本地高速 SSD'
  if (model.value?.in_vram) return '模型当前已在 GPU 显存中，请先点击右侧胶囊退回内存'
  if (model.value?.in_ram) {
    const dist = deviceDistributionSummary.value
    return `模型已常驻系统内存 (0 显存占用)${dist ? ` · ${dist}` : ''}，点击从系统内存卸载`
  }
  return `从本地 SSD 入驻系统内存 RAM (参考约 ${model.value?.ram_hint_gb || 0} GB)`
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

// 槽位 3：GPU 显存 VRAM
const isManagedVram = computed(() => {
  const detail = model.value?.device_detail || ''
  return Boolean(
    model.value?.in_vram &&
      (detail === 'cuda:auto_offload' ||
        detail === 'comfyui:managed_vram' ||
        detail.includes('managed') ||
        detail.includes('offload')),
  )
})

const vramLabel = computed(() => {
  if (vramRunning.value) {
    const act = activeOpForThis.value?.action
    if (act === 'unload_vram') return '退回中...'
    return typeof activeOpForThis.value?.progress_pct === 'number' ? `加载 ${opPct.value}%` : '加载中...'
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
    const modeDesc = isManagedVram.value
      ? `受管显存按需迁移已激活 (${model.value.device_detail})`
      : '全量 CUDA 显存驻留已就绪'
    const dist = deviceDistributionSummary.value
    return `${modeDesc}${dist ? ` · ${dist}` : ''} · 点击退回系统内存 RAM`
  }
  if (!model.value?.in_ram) {
    return '严禁跳过系统内存直进显存，请先点击「入驻内存」'
  }
  return `从系统内存推入 GPU 显存激活推理 (参考约 ${model.value?.vram_hint_gb || 0} GB)`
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
    <!-- 槽位 1：本地高速 SSD（绿底已落盘 + 悬浮变红删除；上次失败浅红描边；拉取中渐变锁定禁取消） -->
    <button
      type="button"
      class="res-capsule slot-disk"
      :class="{
        'is-disk-ready': model?.local_disk_ready && !isSyncingDisk && !isClearingDisk,
        'can-hover-delete': canClearDisk,
        'is-progress': isSyncingDisk || isClearingDisk,
        'is-failed-outline': isDiskFailed && !isSyncingDisk,
      }"
      :style="isSyncingDisk ? { '--fill-pct': `${diskPct}%` } : undefined"
      :disabled="diskDisabled"
      :title="diskTitle"
      @mouseenter="hoverSlot = 'disk'"
      @mouseleave="hoverSlot = null"
      @click.stop="onDiskClick"
    >
      <span class="cap-label">{{ diskLabel }}</span>
    </button>

    <!-- 槽位 2：系统内存 RAM（常驻蓝底 + 悬浮变红卸载；执行中锁定原位进度） -->
    <button
      type="button"
      class="res-capsule slot-ram"
      :class="{
        'is-ram-ready': model?.in_ram && !model?.in_vram && !ramRunning,
        'is-ram-base': model?.in_vram && !ramRunning,
        'is-progress': ramRunning,
      }"
      :style="ramRunning ? { '--fill-pct': `${opPct}%` } : undefined"
      :disabled="ramDisabled"
      :title="ramTitle"
      @mouseenter="hoverSlot = 'ram'"
      @mouseleave="hoverSlot = null"
      @click.stop="onRamClick"
    >
      <span class="cap-label">{{ ramLabel }}</span>
    </button>

    <!-- 槽位 3：GPU 显存 VRAM（就绪深绿底 + L4 受管显存字节分布 Tooltip + 悬浮变红退回内存） -->
    <button
      type="button"
      class="res-capsule slot-vram"
      :class="{
        'is-vram-ready': model?.in_vram && !vramRunning,
        'is-vram-primed': model?.in_ram && !model?.in_vram && !vramRunning,
        'is-progress': vramRunning,
      }"
      :style="vramRunning ? { '--fill-pct': `${opPct}%` } : undefined"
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
/* 几何铁律：3 个等高定宽胶囊单行排列，永不换行、永不插第 4 个按钮，0px 变形；配色还原老版极简柔和风 */
.capsule-group {
  display: grid;
  grid-template-columns: repeat(3, minmax(88px, 1fr));
  gap: 6px;
  width: 100%;
  height: 30px;
  align-items: center;
  flex-shrink: 0;
}

.capsule-group.compact {
  width: 296px;
}

/* 窄屏卡片内：等分三槽不溢出（顶栏 compact 版保持既定宽度） */
@media (max-width: 560px) {
  .capsule-group:not(.compact) {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

.res-capsule {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 0;
  width: 100%;
  height: 30px;
  padding: 0 9px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition: background-color 0.14s ease, color 0.14s ease, border-color 0.14s ease;
}

.cap-label {
  position: relative;
  z-index: 1;
  overflow: hidden;
  text-overflow: ellipsis;
}

.res-capsule:hover:not(:disabled) {
  background: var(--bg-panel);
  border-color: #c2d7f8;
  color: var(--text-main);
}

.res-capsule:disabled {
  opacity: 0.45;
}

/* 原位柔和渐变进度层：锁定不可点，等宽数字随 --fill-pct 推进 */
.res-capsule.is-progress {
  opacity: 1 !important;
  border-color: #bdd6fb;
  color: var(--primary);
  background: linear-gradient(
    90deg,
    #d3e3fd 0%,
    #d3e3fd var(--fill-pct, 38%),
    #f0f5fe var(--fill-pct, 38%),
    #f0f5fe 100%
  );
}

/* 槽位 1：上次失败浅红描边（点击直接重新拉取） */
.res-capsule.is-failed-outline {
  background: #fff9f8;
  border-color: var(--danger-border);
  color: var(--danger);
}

.res-capsule.is-failed-outline:hover:not(:disabled) {
  background: var(--danger-bg);
  border-color: #e9a7a1;
  color: var(--danger);
}

/* 槽位 1：老版柔和浅绿已落盘 (#f1f6f3)，未驻留 RAM/VRAM 时悬浮原位变红清理缓存 */
.res-capsule.is-disk-ready {
  opacity: 1;
  background: #f1f6f3;
  border-color: #cde3d5;
  color: #2c6e49;
}

.res-capsule.is-disk-ready.can-hover-delete:hover:not(:disabled) {
  background: var(--danger-bg);
  border-color: var(--danger-border);
  color: var(--danger);
}

/* 槽位 2：老版淡蓝内存常驻 (#e8f0fe)，悬浮原位柔和变红卸载 */
.res-capsule.is-ram-ready {
  background: var(--primary-soft-bg);
  border-color: #bdd6fb;
  color: var(--primary);
}

.res-capsule.is-ram-ready:hover:not(:disabled) {
  background: var(--danger-bg);
  border-color: var(--danger-border);
  color: var(--danger);
}

.res-capsule.is-ram-base {
  opacity: 0.78;
  background: var(--bg-panel);
  border-color: #d6e2f5;
  color: var(--text-secondary);
}

/* 槽位 3：可加载显存 & 老版优雅淡绿就绪 (#eaf5ee)，悬浮原位柔和变红退回内存 */
.res-capsule.is-vram-primed {
  background: var(--bg-page);
  border-color: #b7d2f9;
  color: var(--primary);
}

.res-capsule.is-vram-ready {
  background: var(--ok-bg);
  border-color: var(--ok-border);
  color: var(--ok);
}

.res-capsule.is-vram-ready:hover:not(:disabled) {
  background: var(--danger-bg);
  border-color: var(--danger-border);
  color: var(--danger);
}
</style>
