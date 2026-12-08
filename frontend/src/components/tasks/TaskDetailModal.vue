<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { fetchTaskDetail } from '@/api/tasks'
import MarkdownJsonBlock from '@/components/common/MarkdownJsonBlock.vue'
import EphemeralMediaNotice from '@/components/stage/EphemeralMediaNotice.vue'
import { MODEL_SPECS } from '@/specs/models'
import { useWorkspaceStore } from '@/stores/workspace'
import type { TaskRecord } from '@/types/gateway'

const ws = useWorkspaceStore()
const task = ref<TaskRecord | null>(null)
const loading = ref(false)
const scrollBody = ref<HTMLElement | null>(null)
let pollTimer: number | null = null
let activeReqSeq = 0
let detailAbort: AbortController | null = null

const isOpen = computed(() => Boolean(ws.detailTaskId))
const modelSpec = computed(() => (task.value ? MODEL_SPECS[task.value.model] : null))

const previewJsonTranslation = computed<unknown | null>(() => {
  const t = task.value
  if (!t || !t.result) return null
  const raw = String(t.result.translated_text || '')
  const trimmed = raw.trim()
  if (!trimmed) return null
  const isJsonFmt = t.request_details?.format_type === 'json'
  const looksJson =
    (trimmed.startsWith('{') && trimmed.endsWith('}')) ||
    (trimmed.startsWith('[') && trimmed.endsWith(']'))
  if (!isJsonFmt && !looksJson) return null
  try {
    const parsed = JSON.parse(trimmed)
    if (parsed && typeof parsed === 'object') return parsed
  } catch {
    if (isJsonFmt) return raw
  }
  return null
})

function stopLivePoll(): void {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

async function loadDetail(taskId: string, resetScroll: boolean, seq = activeReqSeq): Promise<void> {
  detailAbort?.abort()
  const controller = new AbortController()
  detailAbort = controller
  if (resetScroll) loading.value = true
  try {
    const data = await fetchTaskDetail(taskId, controller.signal)
    // 严格防止快速切换任务时慢请求晚归串数据显示上一条任务
    if (seq !== activeReqSeq || ws.detailTaskId !== taskId) return
    task.value = data
    if (resetScroll) {
      await nextTick()
      if (scrollBody.value) scrollBody.value.scrollTop = 0
    }
    if (data.status === 'queued' || data.status === 'running') {
      if (pollTimer === null) {
        pollTimer = window.setInterval(() => {
          if (ws.detailTaskId === taskId && seq === activeReqSeq) {
            void loadDetail(taskId, false, seq)
          }
        }, 2000)
      }
    } else {
      stopLivePoll()
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') return
  } finally {
    if (seq === activeReqSeq) {
      loading.value = false
    }
  }
}

watch(
  () => ws.detailTaskId,
  (id) => {
    stopLivePoll()
    detailAbort?.abort()
    detailAbort = null
    const nextSeq = ++activeReqSeq
    task.value = null
    if (id) {
      if (scrollBody.value) scrollBody.value.scrollTop = 0
      void loadDetail(id, true, nextSeq)
    } else {
      loading.value = false
    }
  },
  { immediate: true },
)

function onKeyDown(e: KeyboardEvent): void {
  if (e.key === 'Escape' && isOpen.value) {
    ws.closeTaskDetail()
  }
}

onMounted(() => window.addEventListener('keydown', onKeyDown))
onBeforeUnmount(() => {
  stopLivePoll()
  detailAbort?.abort()
  window.removeEventListener('keydown', onKeyDown)
})

function formatTs(ts?: number | null): string {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false })
}

const statusLabelMap: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '执行失败',
  cancelled: '已手动停止',
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="isOpen"
      class="modal-backdrop"
      data-testid="task-detail-modal"
      @click.self="ws.closeTaskDetail()"
    >
      <div class="modal-panel" role="dialog" aria-modal="true">
        <header class="modal-header">
          <div class="header-left">
            <img v-if="modelSpec" :src="modelSpec.logo" :alt="modelSpec.shortName" class="modal-logo" />
            <div>
              <div class="modal-title">
                任务全链路详情 · {{ modelSpec?.shortName || task?.model || '' }}
              </div>
              <code class="modal-tid">{{ ws.detailTaskId }}</code>
            </div>
          </div>
          <button type="button" class="btn-pill" @click="ws.closeTaskDetail()">
            关闭弹窗 (Esc)
          </button>
        </header>

        <div ref="scrollBody" class="modal-body">
          <div v-if="loading && !task" class="loading-box">正在从 PostgreSQL 读取任务记录...</div>

          <template v-else-if="task">
            <!-- 1. 4 格核心摘要 -->
            <div class="kpi-grid">
              <div class="kpi-box">
                <span class="kpi-label">模型与接口</span>
                <strong class="kpi-val">{{ modelSpec?.shortName || task.model }}</strong>
                <span class="kpi-sub">{{ task.endpoint || modelSpec?.endpoint }}</span>
              </div>
              <div class="kpi-box">
                <span class="kpi-label">状态与调用模式</span>
                <div>
                  <span class="status-badge" :class="task.status">
                    {{ statusLabelMap[task.status] || task.status }}
                  </span>
                </div>
                <span class="kpi-sub">{{ task.mode === 'sync' ? '同步调用 (sync)' : '异步队列 (async)' }}</span>
              </div>
              <div class="kpi-box">
                <span class="kpi-label">执行耗时</span>
                <strong class="kpi-val">{{ task.elapsed_sec ?? 0 }} 秒</strong>
                <span class="kpi-sub">创建于 {{ formatTs(task.created_at) }}</span>
              </div>
              <div class="kpi-box">
                <span class="kpi-label">算力实例与媒体状态</span>
                <strong class="kpi-val">
                  {{
                    !task.has_ephemeral_media
                      ? '结构化持久入库'
                      : task.media_available
                        ? '临时媒体可下载'
                        : '临时媒体已释放'
                  }}
                </strong>
                <span class="kpi-sub">节点 {{ (task.node_boot_id || 'local').slice(0, 10) }}</span>
              </div>
            </div>

            <!-- 2. 产物直接预览区 -->
            <section v-if="task.status === 'succeeded' && task.result" class="detail-section">
              <h4>推理产物预览</h4>

              <EphemeralMediaNotice
                v-if="task.has_ephemeral_media && task.media_available === false"
                :media-files="task.media_files"
              />

              <div
                v-else-if="task.model === 'minimax_h3' && typeof task.result.url === 'string'"
                class="preview-box"
              >
                <video
                  class="detail-video"
                  :src="String(task.result.url)"
                  controls
                  playsinline
                ></video>
                <div class="preview-actions">
                  <a
                    class="btn-pill primary"
                    :href="String(task.result.url)"
                    :download="String(task.result.filename || 'video.mp4')"
                    target="_blank"
                    rel="noopener"
                  >
                    及时下载视频文件
                  </a>
                </div>
              </div>

              <div
                v-else-if="task.model === 'flux3_klein' && Array.isArray(task.result.images)"
                class="flux-preview-grid"
              >
                <div
                  v-for="(img, idx) in task.result.images as Array<Record<string, unknown>>"
                  :key="idx"
                  class="flux-preview-card"
                >
                  <img
                    v-if="img.url"
                    :src="String(img.url)"
                    :alt="String(img.filename)"
                    class="detail-img"
                  />
                  <div class="flux-card-foot">
                    <span>{{ img.width }}×{{ img.height }} · Seed {{ img.seed }}</span>
                    <a
                      v-if="img.url"
                      class="btn-pill primary"
                      :href="String(img.url)"
                      :download="String(img.filename || 'flux.png')"
                      target="_blank"
                      rel="noopener"
                    >
                      下载
                    </a>
                  </div>
                </div>
              </div>

              <div
                v-else-if="task.model === 'bs_roformer' && Array.isArray(task.result.stems)"
                class="stems-preview"
              >
                <div
                  v-for="s in task.result.stems as Array<Record<string, unknown>>"
                  :key="String(s.filename)"
                  class="stem-row"
                >
                  <div class="stem-row-top">
                    <strong>{{ s.stem }} ({{ s.filename }})</strong>
                    <a
                      v-if="s.url"
                      class="btn-pill primary"
                      :href="String(s.url)"
                      :download="String(s.filename)"
                      target="_blank"
                      rel="noopener"
                    >
                      下载音轨
                    </a>
                  </div>
                  <audio v-if="s.url" :src="String(s.url)" controls class="full-audio"></audio>
                </div>
              </div>

              <MarkdownJsonBlock
                v-else-if="previewJsonTranslation !== null"
                :value="previewJsonTranslation"
                lang="json"
                :max-height="260"
              />

              <div
                v-else-if="task.result.translated_text || task.result.text || task.result.srt"
                class="text-preview-card"
              >
                <pre class="preview-pre">{{
                  task.result.translated_text || task.result.text || task.result.srt
                }}</pre>
              </div>
            </section>

            <section v-if="task.error" class="detail-section">
              <h4>异常信息</h4>
              <MarkdownJsonBlock :value="task.error" lang="json" :max-height="220" />
            </section>

            <!-- 3. 纵向执行时间线 -->
            <section class="detail-section">
              <h4>执行过程时间线 ({{ task.timeline.length }} 个节点)</h4>
              <div class="timeline-list">
                <div v-for="(ev, idx) in task.timeline" :key="idx" class="tl-item">
                  <span class="tl-dot" :class="ev.status"></span>
                  <div class="tl-content">
                    <div class="tl-head">
                      <strong>{{ ev.stage }}</strong>
                      <span class="tl-elapsed">+{{ ev.elapsed_sec.toFixed(2) }}s</span>
                    </div>
                    <div class="tl-msg">{{ ev.message }}</div>
                  </div>
                </div>
              </div>
            </section>

            <!-- 4. 规范化 .md-code-block JSON 明细 -->
            <section class="detail-section">
              <h4>请求参数详情（已自动剥离二进制与 Base64 载荷）</h4>
              <MarkdownJsonBlock :value="task.request_details" lang="json" />
            </section>

            <section v-if="task.result" class="detail-section">
              <h4>持久化结构化结果载荷</h4>
              <MarkdownJsonBlock :value="task.result" lang="json" />
            </section>

            <section
              v-if="task.vram_snapshot && Object.keys(task.vram_snapshot).length"
              class="detail-section"
            >
              <h4>推理前后 GPU 显存与系统内存快照</h4>
              <MarkdownJsonBlock :value="task.vram_snapshot" lang="json" :max-height="260" />
            </section>
          </template>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1000;
  background: rgba(15, 23, 42, 0.46);
  backdrop-filter: blur(3px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.modal-panel {
  width: min(940px, 100%);
  max-height: 88dvh;
  background: var(--bg-surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-modal);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--border-light);
  background: var(--bg-subtle);
  flex-shrink: 0;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.modal-logo {
  width: 28px;
  height: 28px;
  object-fit: contain;
}

.modal-title {
  font-size: 14.5px;
  font-weight: 700;
}

.modal-tid {
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--text-muted);
}

.modal-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 18px 20px 26px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

@media (max-width: 780px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.kpi-box {
  padding: 11px 13px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.kpi-label {
  font-size: 11.5px;
  color: var(--text-muted);
}

.kpi-val {
  font-size: 13.5px;
  font-weight: 700;
}

.kpi-sub {
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.detail-section h4 {
  margin: 0 0 9px;
  font-size: 13px;
  font-weight: 700;
  color: var(--text-main);
}

.preview-box {
  padding: 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.detail-video {
  max-width: 100%;
  max-height: 360px;
  border-radius: var(--radius-sm);
}

.flux-preview-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}

.flux-preview-card {
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  padding: 10px;
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.detail-img {
  width: 100%;
  max-height: 280px;
  object-fit: contain;
  border-radius: var(--radius-sm);
}

.flux-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.stems-preview {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.stem-row {
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.stem-row-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.full-audio {
  width: 100%;
  height: 34px;
}

.text-preview-card {
  padding: 12px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  max-height: 220px;
  overflow-y: auto;
}

.preview-pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-sans);
  font-size: 13px;
}

.timeline-list {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-left: 6px;
}

.tl-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.tl-dot {
  margin-top: 5px;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--primary);
  flex-shrink: 0;
}

.tl-dot.ok {
  background: var(--ok);
}

.tl-dot.warn {
  background: var(--warn);
}

.tl-dot.err {
  background: var(--danger);
}

.tl-content {
  flex: 1;
  padding: 8px 11px;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
}

.tl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
}

.tl-elapsed {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-muted);
}

.tl-msg {
  margin-top: 2px;
  font-size: 12px;
  color: var(--text-secondary);
}

.loading-box {
  padding: 36px;
  text-align: center;
  color: var(--text-muted);
}
</style>
