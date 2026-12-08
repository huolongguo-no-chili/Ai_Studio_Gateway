import type { ModelId, TaskMode, TaskRecord, TaskStatus, TasksPageResponse } from '@/types/gateway'
import { apiRequest } from './client'

export interface TasksQuery {
  model?: ModelId | ''
  status?: TaskStatus | ''
  mode?: TaskMode | ''
  active?: boolean
  page?: number
  page_size?: number
}

export async function fetchTasksPage(query: TasksQuery = {}): Promise<TasksPageResponse> {
  const params = new URLSearchParams()
  if (query.model) params.set('model', query.model)
  if (query.status) params.set('status', query.status)
  if (query.mode) params.set('mode', query.mode)
  if (query.active) params.set('active', 'true')
  if (query.page !== undefined) params.set('page', String(query.page))
  if (query.page_size !== undefined) params.set('page_size', String(query.page_size))
  const qs = params.toString()
  const raw = await apiRequest<TasksPageResponse>(`/api/v1/tasks${qs ? `?${qs}` : ''}`)
  const normalized = raw.items || raw.tasks || []
  return {
    ...raw,
    items: normalized,
    tasks: normalized,
  }
}

export function fetchTaskByKey(key: string): Promise<TaskRecord | null> {
  return apiRequest('/api/v1/tasks/by-key', { headers: { 'Idempotency-Key': key } })
}

export function fetchTaskDetail(taskId: string, signal?: AbortSignal): Promise<TaskRecord> {
  return apiRequest<TaskRecord>(`/api/v1/tasks/${encodeURIComponent(taskId)}`, { signal })
}

export function cancelInferenceTask(taskId: string): Promise<TaskRecord> {
  return apiRequest<TaskRecord>(`/api/v1/tasks/${encodeURIComponent(taskId)}/cancel`, {
    method: 'POST',
  })
}

export function deleteInferenceTask(
  taskId: string,
  deleteFiles = false,
): Promise<{ deleted: string; removed_files: string[] }> {
  return apiRequest(`/api/v1/tasks/${encodeURIComponent(taskId)}?delete_files=${deleteFiles}`, {
    method: 'DELETE',
  })
}

export function submitModelInference(
  endpoint: string,
  payload: Record<string, unknown>,
  formData?: FormData | null,
  options?: { signal?: AbortSignal; idempotencyKey?: string },
): Promise<TaskRecord | Record<string, unknown> | string> {
  const extraHeaders: Record<string, string> = {}
  if (options?.idempotencyKey) {
    extraHeaders['Idempotency-Key'] = options.idempotencyKey
  }
  if (formData) {
    return apiRequest(endpoint, {
      method: 'POST',
      formData,
      signal: options?.signal,
      headers: extraHeaders,
    })
  }
  return apiRequest(endpoint, {
    method: 'POST',
    json: payload,
    signal: options?.signal,
    headers: extraHeaders,
  })
}
