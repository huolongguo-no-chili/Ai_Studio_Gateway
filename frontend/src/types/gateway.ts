export type ModelId =
  | 'minimax_h3'
  | 'flux3_klein'
  | 'hy_mt3'
  | 'qwen3_asr'
  | 'qwen3_aligner'
  | 'bs_roformer'

export type StageKind = 'visual' | 'translate' | 'audio'

export type TaskStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export type TaskMode = 'async' | 'sync'

export interface DiskSyncStatus {
  seq: number
  phase?: string | null
  op_id?: string | null
  status: 'idle' | 'running' | 'succeeded' | 'failed' | 'cancelled'
  progress_pct: number
  copied_gb: number
  total_gb: number
  speed_mb_s: number
  eta_sec?: number | null
  done_files: number
  total_files: number
  current_file?: string | null
  message?: string | null
  error?: string | null
}

export interface ResourceOpStatus {
  op_id?: string | null
  status: 'idle' | 'running' | 'succeeded' | 'failed'
  action?: string | null
  model?: string | null
  started_at?: number | null
  finished_at?: number | null
  elapsed_sec?: number | null
  progress_pct?: number | null
  message?: string | null
  error?: string | null
  error_details?: Record<string, unknown> | null
}

export interface ModelStatusItem {
  id: ModelId
  name: string
  repo: string
  category: string
  endpoint: string
  default_async: boolean
  vram_hint_gb: number
  ram_hint_gb: number
  isolated_venv: boolean
  disk_ready: boolean
  drive_checked: boolean
  drive_ready: boolean
  local_disk_ready: boolean
  needs_disk_sync: boolean
  update_available?: boolean | null
  local_cached_gb: number
  total_size_gb: number
  disk_sync?: DiskSyncStatus | null
  resident: boolean
  in_vram: boolean
  in_ram: boolean
  device_detail: string
  evidence: Record<string, unknown>
  model_dir: string
  missing_files: string[]
}

export interface ModelsListResponse {
  resident_model?: string | null
  vram_models: ModelId[]
  ram_models: ModelId[]
  uncertain_models: string[]
  models: ModelStatusItem[]
}

export interface SystemHealthResponse {
  status: 'ok'
  version: string
  boot_id?: string | null
  uptime_sec: number
  cuda_available: boolean
  gpu_name: string
  vram_used_gb: number
  vram_free_gb: number
  vram_total_gb: number
  vram_utilization_pct: number
  gpu_utilization_pct: number
  ram_used_gb: number
  ram_free_gb: number
  ram_total_gb: number
  ram_utilization_pct: number
  disk_used_gb: number
  disk_free_gb: number
  disk_total_gb: number
  disk_utilization_pct: number
  resident_model?: string | null
  vram_models: ModelId[]
  ram_models: ModelId[]
  uncertain_models: string[]
  model_states: Record<string, Record<string, unknown>>
  busy: boolean
  active_model?: string | null
  busy_detail?: string | null
  busy_progress_pct?: number | null
  resource_op?: ResourceOpStatus | null
  disk_ops: Record<string, DiskSyncStatus>
  subservices: Record<string, string>
  queue_length: number
  running_tasks: number
  total_tasks: number
}

export interface TaskTimelineEvent {
  ts: number
  elapsed_sec: number
  stage: string
  status: 'info' | 'ok' | 'warn' | 'err'
  message: string
}

export interface TaskProgress {
  observed_at?: number | null
  stage: string
  progress_pct?: number | null
}

export interface ErrorDetail {
  code: string
  message: string
  details?: unknown
}

export interface TaskRecord {
  task_id: string
  node_boot_id?: string | null
  model: ModelId
  mode: TaskMode
  endpoint?: string | null
  status: TaskStatus
  phase?: string | null
  seq: number
  progress?: TaskProgress | null
  created_at: number
  started_at?: number | null
  finished_at?: number | null
  cancel_requested_at?: number | null
  engine_stopped_at?: number | null
  elapsed_sec?: number | null
  params_summary: Record<string, unknown>
  request_details: Record<string, unknown>
  timeline: TaskTimelineEvent[]
  vram_snapshot: Record<string, unknown>
  has_ephemeral_media: boolean
  media_available?: boolean | null
  media_files?: string[]
  result?: Record<string, unknown> | null
  error?: ErrorDetail | null
  poll_url?: string | null
}

export interface TasksPageResponse {
  items?: TaskRecord[]
  tasks: TaskRecord[]
  count: number
  total: number
  page: number
  page_size: number
  next_cursor?: string | null
}

export interface LocalMediaEntry {
  id: string
  file?: File
  urlRef?: string
  name: string
  sizeBytes?: number
  previewUrl?: string
  mimeType?: string
}
