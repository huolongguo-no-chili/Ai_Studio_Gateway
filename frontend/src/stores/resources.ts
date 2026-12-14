import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { ApiError } from '@/api/client'
import {
  clearDiskCache,
  fetchModelsList,
  fetchSystemHealth,
  preloadModelRam,
  preloadModelVram,
  startDiskSync,
  unloadModelRam,
  unloadModelVram,
} from '@/api/system'
import { MODEL_ORDER } from '@/specs/models'
import type {
  DiskSyncStatus,
  ModelId,
  ModelStatusItem,
  SystemHealthResponse,
} from '@/types/gateway'
import { useConnectionStore } from './connection'

export const useResourcesStore = defineStore('resources', () => {
  const health = ref<SystemHealthResponse | null>(null)
  const modelsMap = ref<Record<string, ModelStatusItem>>({})
  const scanningDrive = ref<boolean>(false)
  const startingDiskModel = ref<Record<string, boolean>>({})
  const clearingModel = ref<Record<string, boolean>>({})
  const submittingResourceModel = ref<string | null>(null)
  let pollTimer: number | null = null
  let refreshInFlight: Promise<void> | undefined
  let snapshotNumber = 0
  let seenFirstHealth = false
  let notifiedFailedResourceOpKey: string | null = null
  const acceptedPulls = new Map<ModelId, number>()

  const orderedModels = computed<ModelStatusItem[]>(() =>
    MODEL_ORDER.map((id) => modelsMap.value[id]).filter((m): m is ModelStatusItem => Boolean(m)),
  )

  function getModelStatus(modelId: ModelId): ModelStatusItem | null {
    return modelsMap.value[modelId] || null
  }

  function getDiskSync(modelId: ModelId): DiskSyncStatus | null {
    return health.value?.disk_ops?.[modelId] || modelsMap.value[modelId]?.disk_sync || null
  }

  function isDiskSyncRunning(modelId: ModelId): boolean {
    if (startingDiskModel.value[modelId]) return true
    const sync = getDiskSync(modelId)
    return sync?.status === 'running'
  }

  function isResourceOpRunningFor(modelId: ModelId): boolean {
    if (submittingResourceModel.value === modelId) return true
    const op = health.value?.resource_op
    return Boolean(op && op.status === 'running' && (op.model === modelId || !op.model))
  }

  function isAnyResourceOpRunning(): boolean {
    if (submittingResourceModel.value) return true
    const op = health.value?.resource_op
    return Boolean(op && op.status === 'running')
  }

  function refreshAll(forceRefresh = false): Promise<void> {
    if (refreshInFlight) {
      return forceRefresh ? refreshInFlight.then(() => refreshAll(true)) : refreshInFlight
    }
    refreshInFlight = readSnapshot(forceRefresh).finally(() => { refreshInFlight = undefined })
    return refreshInFlight
  }

  async function refreshAfterAction(): Promise<void> {
    await refreshInFlight
    await refreshAll()
  }

  async function readSnapshot(forceRefresh: boolean): Promise<void> {
    const version = ++snapshotNumber
    const conn = useConnectionStore()
    try {
      const [h, m] = await Promise.all([
        fetchSystemHealth(forceRefresh),
        fetchModelsList(forceRefresh),
      ])
      health.value = h
      const op = h.resource_op
      if (op && op.status === 'failed') {
        const failKey =
          op.op_id || `${op.action || ''}:${op.model || ''}:${op.finished_at ?? ''}:${op.error || ''}`
        if (!seenFirstHealth) {
          notifiedFailedResourceOpKey = failKey
        } else if (failKey !== notifiedFailedResourceOpKey) {
          notifiedFailedResourceOpKey = failKey
          conn.notify(op.error || op.message || '资源调度失败', 'err', 6000)
        }
      }
      seenFirstHealth = true
      const nextMap: Record<string, ModelStatusItem> = {}
      for (const item of m.models) {
        nextMap[item.id] = item
      }
      modelsMap.value = nextMap
      // A poll that started before acceptance may still report the previous operation.
      // Only a successful post-acceptance snapshot can hand the lock back to disk_ops.
      for (const [mid, acceptedAt] of acceptedPulls) {
        if (version > acceptedAt) {
          acceptedPulls.delete(mid)
          delete startingDiskModel.value[mid]
        }
      }
      conn.markConnected()
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        conn.markUnauthorized()
      } else if (err instanceof Error) {
        conn.offlineError = err.message
      }
    }
  }

  function startPolling(): void {
    if (pollTimer !== null) return
    void refreshAll(false)
    pollTimer = window.setInterval(() => {
      void refreshAll(false)
    }, 2000)
  }

  function stopPolling(): void {
    if (pollTimer !== null) {
      window.clearInterval(pollTimer)
      pollTimer = null
    }
  }

  async function scanDrive(): Promise<void> {
    if (scanningDrive.value) return
    const conn = useConnectionStore()
    scanningDrive.value = true
    try {
      await refreshAll(true)
      conn.notify('已刷新云盘与本地 SSD 权重状态', 'ok')
    } finally {
      scanningDrive.value = false
    }
  }

  async function syncDisk(modelId: ModelId): Promise<void> {
    if (isDiskSyncRunning(modelId) || clearingModel.value[modelId]) return
    const conn = useConnectionStore()
    startingDiskModel.value = { ...startingDiskModel.value, [modelId]: true }
    try {
      await startDiskSync(modelId)
      acceptedPulls.set(modelId, snapshotNumber)
      conn.notify(`已启动本地 SSD 拉取 (${modelId})，拉取期间锁定直至完成`, 'info')
      await refreshAfterAction()
    } catch (err) {
      delete startingDiskModel.value[modelId]
      conn.notify(err instanceof Error ? err.message : '启动磁盘拉取失败', 'err')
    }
  }

  async function clearDisk(modelId: ModelId): Promise<void> {
    if (clearingModel.value[modelId]) return
    const conn = useConnectionStore()
    clearingModel.value = { ...clearingModel.value, [modelId]: true }
    try {
      const opId = getDiskSync(modelId)?.op_id || null
      const res = await clearDiskCache(modelId, opId)
      conn.notify(`已清理本地 SSD 缓存，释放 ${res.freed_gb} GB`, 'ok')
      await refreshAll(true)
    } catch (err) {
      conn.notify(err instanceof Error ? err.message : '清理本地缓存失败', 'err')
    } finally {
      const copy = { ...clearingModel.value }
      delete copy[modelId]
      clearingModel.value = copy
    }
  }

  async function loadRam(modelId: ModelId): Promise<void> {
    if (isAnyResourceOpRunning()) return
    const conn = useConnectionStore()
    submittingResourceModel.value = modelId
    try {
      await preloadModelRam(modelId)
      await refreshAfterAction()
    } catch (err) {
      conn.notify(err instanceof Error ? err.message : '入驻系统内存失败', 'err')
    } finally {
      submittingResourceModel.value = null
    }
  }

  async function unloadRam(modelId?: ModelId | null): Promise<void> {
    if (isAnyResourceOpRunning()) return
    const conn = useConnectionStore()
    submittingResourceModel.value = modelId || 'all'
    try {
      await unloadModelRam(modelId)
      await refreshAfterAction()
    } catch (err) {
      conn.notify(err instanceof Error ? err.message : '卸载系统内存失败', 'err')
    } finally {
      submittingResourceModel.value = null
    }
  }

  async function loadVram(modelId: ModelId): Promise<void> {
    if (isAnyResourceOpRunning()) return
    const conn = useConnectionStore()
    submittingResourceModel.value = modelId
    try {
      await preloadModelVram(modelId)
      await refreshAfterAction()
    } catch (err) {
      conn.notify(err instanceof Error ? err.message : '加载 GPU 显存失败', 'err')
    } finally {
      submittingResourceModel.value = null
    }
  }

  async function unloadVram(modelId?: ModelId | null, keepInRam = true): Promise<void> {
    if (isAnyResourceOpRunning()) return
    const conn = useConnectionStore()
    submittingResourceModel.value = modelId || 'all'
    try {
      await unloadModelVram(modelId, keepInRam)
      await refreshAfterAction()
    } catch (err) {
      conn.notify(err instanceof Error ? err.message : '退回系统内存失败', 'err')
    } finally {
      submittingResourceModel.value = null
    }
  }

  return {
    health,
    modelsMap,
    orderedModels,
    scanningDrive,
    clearingModel,
    getModelStatus,
    getDiskSync,
    isDiskSyncRunning,
    isResourceOpRunningFor,
    isAnyResourceOpRunning,
    refreshAll,
    startPolling,
    stopPolling,
    scanDrive,
    syncDisk,
    clearDisk,
    loadRam,
    unloadRam,
    loadVram,
    unloadVram,
  }
})
