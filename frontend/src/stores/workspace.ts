import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'
import {
  cancelInferenceTask,
  fetchTaskDetail,
  fetchTasksPage,
  submitModelInference,
} from '@/api/tasks'
import {
  MODEL_ORDER,
  MODEL_SPECS,
  buildInferenceSubmission,
  type WorkspaceMediaBag,
} from '@/specs/models'
import type { LocalMediaEntry, ModelId, TaskRecord } from '@/types/gateway'
import { useConnectionStore } from './connection'

function createInitialForms(): Record<ModelId, Record<string, unknown>> {
  const out = {} as Record<ModelId, Record<string, unknown>>
  for (const id of MODEL_ORDER) {
    out[id] = { ...MODEL_SPECS[id].defaults }
  }
  return out
}

function createInitialMedia(): Record<ModelId, WorkspaceMediaBag> {
  const out = {} as Record<ModelId, WorkspaceMediaBag>
  for (const id of MODEL_ORDER) {
    out[id] = {
      firstFrame: null,
      lastFrame: null,
      referenceImages: [],
      audioEntry: null,
      audioUrlInput: '',
    }
  }
  return out
}

export const useWorkspaceStore = defineStore('workspace', () => {
  const forms = reactive<Record<ModelId, Record<string, unknown>>>(createInitialForms())
  const media = reactive<Record<ModelId, WorkspaceMediaBag>>(createInitialMedia())
  const currentTasks = reactive<Record<ModelId, TaskRecord | null>>({
    minimax_h3: null,
    flux3_klein: null,
    hy_mt3: null,
    qwen3_asr: null,
    qwen3_aligner: null,
    bs_roformer: null,
  })
  const submitting = reactive<Record<ModelId, boolean>>({
    minimax_h3: false,
    flux3_klein: false,
    hy_mt3: false,
    qwen3_asr: false,
    qwen3_aligner: false,
    bs_roformer: false,
  })
  const detailTaskId = ref<string | null>(null)
  const watchers = new Map<string, number>()
  const inflightRuns = new Map<
    ModelId,
    { controller: AbortController; idemKey: string; userStopped: boolean }
  >()

  function resetForm(modelId: ModelId): void {
    Object.assign(forms[modelId], { ...MODEL_SPECS[modelId].defaults })
  }

  function isModelTaskActive(modelId: ModelId): boolean {
    if (submitting[modelId]) return true
    const t = currentTasks[modelId]
    return Boolean(t && (t.status === 'queued' || t.status === 'running'))
  }

  function getRunButtonLabel(modelId: ModelId, inVram: boolean): string {
    if (isModelTaskActive(modelId)) {
      const pct = currentTasks[modelId]?.progress?.progress_pct
      if (typeof pct === 'number' && pct >= 0) {
        return `停止任务 · ${Math.round(pct)}%`
      }
      return '停止任务'
    }
    if (!inVram) return '需先加载显存'
    return MODEL_SPECS[modelId].actionLabel
  }

  function clearDeletedTaskReference(taskId: string): void {
    for (const mid of MODEL_ORDER) {
      if (currentTasks[mid]?.task_id === taskId) {
        currentTasks[mid] = null
      }
    }
  }

  function watchTaskUntilSettled(taskId: string, modelId: ModelId): void {
    if (watchers.has(taskId)) return
    const timer = window.setInterval(async () => {
      try {
        const detail = await fetchTaskDetail(taskId)
        if (currentTasks[modelId]?.task_id === taskId || !currentTasks[modelId]) {
          currentTasks[modelId] = detail
        }
        if (detail.status === 'succeeded' || detail.status === 'failed' || detail.status === 'cancelled') {
          window.clearInterval(timer)
          watchers.delete(taskId)
          const conn = useConnectionStore()
          if (detail.status === 'succeeded') {
            conn.notify(`${MODEL_SPECS[modelId].shortName} 推理已完成`, 'ok')
          } else if (detail.status === 'failed') {
            conn.notify(detail.error?.message || '推理执行失败', 'err')
          }
        }
      } catch {
        // 网络瞬断时保持轮询
      }
    }, 1800)
    watchers.set(taskId, timer)
  }

  async function recoverActiveTasks(): Promise<void> {
    try {
      const activePage = await fetchTasksPage({ active: true })
      for (const task of activePage.tasks) {
        const mid = task.model
        if (MODEL_ORDER.includes(mid)) {
          currentTasks[mid] = task
          watchTaskUntilSettled(task.task_id, mid)
        }
      }
      // 对尚无活跃任务的模型，拉取最新一条历史任务方便舞台回看
      const recentPage = await fetchTasksPage({ page: 1, page_size: 18 })
      for (const task of recentPage.tasks) {
        const mid = task.model
        if (MODEL_ORDER.includes(mid) && !currentTasks[mid]) {
          currentTasks[mid] = task
        }
      }
    } catch {
      // 未鉴权或离线时静默跳过
    }
  }

  async function runModel(modelId: ModelId): Promise<void> {
    if (isModelTaskActive(modelId)) return
    const conn = useConnectionStore()
    const spec = MODEL_SPECS[modelId]
    const form = forms[modelId]
    const mBag = media[modelId]

    // 基本前端必填项校验
    if ((modelId === 'minimax_h3' || modelId === 'flux3_klein') && !String(form.prompt || '').trim()) {
      conn.notify('请先输入画面提示词', 'warn')
      return
    }
    if (modelId === 'hy_mt3' && !String(form.text || '').trim()) {
      conn.notify('请先输入待翻译文本', 'warn')
      return
    }
    if (modelId === 'qwen3_aligner' && !String(form.text || '').trim()) {
      conn.notify('请先输入需要对齐的已知台词或歌词原文', 'warn')
      return
    }
    if (
      (modelId === 'qwen3_asr' || modelId === 'qwen3_aligner' || modelId === 'bs_roformer') &&
      !mBag.audioEntry?.file &&
      !mBag.audioEntry?.urlRef &&
      !mBag.audioUrlInput.trim()
    ) {
      conn.notify('请先选择音视频文件或填入音频 URL / Base64', 'warn')
      return
    }

    let built
    try {
      built = buildInferenceSubmission(modelId, form, mBag)
    } catch (err) {
      conn.notify(`参数格式错误: ${err instanceof Error ? err.message : String(err)}`, 'err')
      return
    }

    const idemKey = `ui_${modelId}_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
    const controller = new AbortController()
    const runCtx = { controller, idemKey, userStopped: false }
    inflightRuns.set(modelId, runCtx)
    submitting[modelId] = true

    // 同步模式下，请求阻塞期间自动后台捕获后端已入库的活跃 task_id，确保实时进度展示与点「停止任务」100% 生效
    let syncAttachTimer: number | null = null
    if (!built.isAsync) {
      syncAttachTimer = window.setTimeout(async () => {
        if (!submitting[modelId] || runCtx.userStopped) return
        try {
          const active = await fetchTasksPage({ model: modelId, active: true })
          const hit = active.tasks[0]
          if (hit && submitting[modelId]) {
            currentTasks[modelId] = hit
            watchTaskUntilSettled(hit.task_id, modelId)
          }
        } catch {
          // 忽略探测瞬断
        }
      }, 150)
    }

    try {
      const resp = await submitModelInference(spec.endpoint, built.payload, built.formData, {
        signal: controller.signal,
        idempotencyKey: idemKey,
      })
      if (resp && typeof resp === 'object' && 'task_id' in resp && 'status' in resp) {
        const task = resp as TaskRecord
        currentTasks[modelId] = task
        if (task.status === 'queued' || task.status === 'running') {
          watchTaskUntilSettled(task.task_id, modelId)
        }
      } else {
        const latest = await fetchTasksPage({ model: modelId, page: 1, page_size: 1 })
        if (latest.tasks.length > 0) {
          currentTasks[modelId] = latest.tasks[0]
        } else {
          const wrappedResult =
            typeof resp === 'string' ? { text: resp } : (resp as Record<string, unknown>)
          currentTasks[modelId] = {
            task_id: 'sync_local',
            model: modelId,
            mode: 'sync',
            status: 'succeeded',
            seq: 1,
            created_at: Date.now() / 1000,
            params_summary: {},
            request_details: built.payload,
            timeline: [],
            vram_snapshot: {},
            has_ephemeral_media:
              modelId === 'minimax_h3' || modelId === 'flux3_klein' || modelId === 'bs_roformer',
            media_available: true,
            result: wrappedResult,
          }
        }
        conn.notify(`${spec.shortName} 同步推理已完成`, 'ok')
      }
    } catch (err) {
      if (runCtx.userStopped || (err instanceof DOMException && err.name === 'AbortError')) {
        return
      }
      conn.notify(err instanceof Error ? err.message : '提交推理请求失败', 'err')
    } finally {
      if (syncAttachTimer !== null) window.clearTimeout(syncAttachTimer)
      if (inflightRuns.get(modelId) === runCtx) {
        inflightRuns.delete(modelId)
      }
      submitting[modelId] = false
    }
  }

  async function stopActiveTask(modelId: ModelId): Promise<void> {
    const conn = useConnectionStore()
    const inflight = inflightRuns.get(modelId)
    let targetTask = currentTasks[modelId]

    // 若为同步阻塞请求且尚未附着到活跃 task_id，先向后端查询当前模型的活跃任务 ID
    if ((!targetTask || (targetTask.status !== 'queued' && targetTask.status !== 'running')) && inflight) {
      try {
        const active = await fetchTasksPage({ model: modelId, active: true })
        if (active.tasks.length > 0) {
          targetTask = active.tasks[0]
          currentTasks[modelId] = targetTask
        }
      } catch {
        // 忽略查询异常继续尝试中止
      }
    }

    if (inflight) {
      inflight.userStopped = true
      inflight.controller.abort()
    }

    if (!targetTask || (targetTask.status !== 'queued' && targetTask.status !== 'running')) {
      if (inflight) {
        conn.notify('已中止同步推理请求', 'warn')
      }
      return
    }

    try {
      const updated = await cancelInferenceTask(targetTask.task_id)
      currentTasks[modelId] = updated
      conn.notify('已发送任务停止信号', 'warn')
    } catch (err) {
      conn.notify(err instanceof Error ? err.message : '停止任务失败', 'err')
    }
  }

  function pipeImageToMiniMaxFirstFrame(imageUrl: string, filename: string): void {
    const entry: LocalMediaEntry = {
      id: `pipe_${Date.now()}`,
      urlRef: imageUrl,
      previewUrl: imageUrl,
      name: filename || 'flux_reference.png',
    }
    media.minimax_h3.firstFrame = entry
  }

  function pipeImageToFluxReference(imageUrl: string, filename: string): void {
    if (media.flux3_klein.referenceImages.length >= 10) return
    media.flux3_klein.referenceImages.push({
      id: `ref_${Date.now()}`,
      urlRef: imageUrl,
      previewUrl: imageUrl,
      name: filename || 'flux_ref.png',
    })
  }

  function pipeTextToTranslator(text: string, isSrt = false): void {
    forms.hy_mt3.text = text
    if (isSrt) forms.hy_mt3.format_type = 'srt'
  }

  function pipeAsrToAligner(text: string): void {
    forms.qwen3_aligner.text = text
    if (media.qwen3_asr.audioEntry) {
      media.qwen3_aligner.audioEntry = media.qwen3_asr.audioEntry
    } else if (media.qwen3_asr.audioUrlInput) {
      media.qwen3_aligner.audioUrlInput = media.qwen3_asr.audioUrlInput
    }
  }

  function openTaskDetail(taskId: string): void {
    detailTaskId.value = taskId
  }

  function closeTaskDetail(): void {
    detailTaskId.value = null
  }

  return {
    forms,
    media,
    currentTasks,
    submitting,
    detailTaskId,
    resetForm,
    isModelTaskActive,
    getRunButtonLabel,
    clearDeletedTaskReference,
    recoverActiveTasks,
    runModel,
    stopActiveTask,
    pipeImageToMiniMaxFirstFrame,
    pipeImageToFluxReference,
    pipeTextToTranslator,
    pipeAsrToAligner,
    openTaskDetail,
    closeTaskDetail,
  }
})
