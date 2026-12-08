import type {
  DiskSyncStatus,
  ModelId,
  ModelsListResponse,
  SystemHealthResponse,
} from '@/types/gateway'
import { apiRequest } from './client'

export function fetchSystemHealth(refresh = false): Promise<SystemHealthResponse> {
  return apiRequest<SystemHealthResponse>(`/api/v1/system/health${refresh ? '?refresh=true' : ''}`)
}

export function fetchModelsList(refresh = false): Promise<ModelsListResponse> {
  return apiRequest<ModelsListResponse>(`/api/v1/system/models${refresh ? '?refresh=true' : ''}`)
}

export function startDiskSync(model: ModelId): Promise<{ accepted: boolean; model: ModelId; sync: DiskSyncStatus }> {
  return apiRequest('/api/v1/system/disk/sync', {
    method: 'POST',
    json: { model },
  })
}

export function clearDiskCache(
  model?: ModelId | null,
  opId?: string | null,
): Promise<{ cleared_models: string[]; freed_gb: number }> {
  return apiRequest('/api/v1/system/disk/clear', {
    method: 'POST',
    json: { model: model || null, op_id: opId || null },
  })
}

export function preloadModelRam(model: ModelId): Promise<{ accepted?: boolean }> {
  return apiRequest('/api/v1/system/ram/preload', {
    method: 'POST',
    json: { model, async_mode: true },
  })
}

export function unloadModelRam(model?: ModelId | null): Promise<{ accepted?: boolean }> {
  return apiRequest('/api/v1/system/ram/unload', {
    method: 'POST',
    json: { model: model || null, async_mode: true },
  })
}

export function preloadModelVram(model: ModelId): Promise<{ accepted?: boolean }> {
  return apiRequest('/api/v1/system/vram/preload', {
    method: 'POST',
    json: { model, async_mode: true },
  })
}

export function unloadModelVram(
  model?: ModelId | null,
  keepInRam = true,
): Promise<{ accepted?: boolean }> {
  return apiRequest('/api/v1/system/vram/unload', {
    method: 'POST',
    json: { model: model || null, keep_in_ram: keepInRam, async_mode: true },
  })
}
