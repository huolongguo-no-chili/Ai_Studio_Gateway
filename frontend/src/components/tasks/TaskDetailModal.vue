<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { translationJsonText } from '@/components/stage/translation'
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

const previewJsonTranslation = computed(() => {
  const result = task.value?.result
  if (!result) return null
  const lines = Array.isArray(result.translations) && result.translations.length
    ? result.translations.map(String)
    : typeof result.translated_text === 'string' ? [result.translated_text] : []
  return translationJsonText(lines, task.value?.request_details?.format_type)
})

function stopLivePoll(): void {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer)
    pollTimer = null
  }
}

async function loadDetail(taskId: string, resetScroll: boolean, seq = activeReqSeq): Promise<void> {
  if (detailAbort) return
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
  } catch {
    // 网络暂时不可用时保留最后一份详情并继续刷新。
  } finally {
    if (seq === activeReqSeq && ws.detailTaskId === taskId && !controller.signal.aborted) {
      detailAbort = null
      loading.value = false
      if (!task.value || task.value.status === 'queued' || task.value.status === 'running') {
        pollTimer = window.setTimeout(() => loadDetail(taskId, false, seq), 2000)
      }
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
            <div v-if="modelSpec" class="modal-avatar">
              <img :src="modelSpec.logo" :alt="modelSpec.shortName" class="modal-logo" />
            </div>
            <div>
              <div class="modal-title-row">
                <span class="modal-title">{{ modelSpec?.shortName || task?.model || '任务详情' }}</span>
                <span v-if="task" class="status-badge" :class="task.status">
                  {{ statusLabelMap[task.status] || task.status }}
                </span>
              </div>
              <code class="modal-tid">{{ ws.detailTaskId }}</code>
            </div>
          </div>
          <button
            type="button"
            class="modal-close-btn"
            title="关闭 (Esc)"
            aria-label="关闭"
            @click="ws.closeTaskDetail()"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </header>

        <div ref="scrollBody" class="modal-body">
          <div v-if="loading && !task" class="loading-box">加载中...</div>

          <template v-else-if="task">
            <!-- 1. 4 格核心摘要 -->
            <div class="kpi-grid">
              <div class="kpi-box">
                <span class="kpi-label">模型</span>
                <strong class="kpi-val">{{ modelSpec?.shortName || task.model }}</strong>
                <span class="kpi-sub">{{ task.endpoint || modelSpec?.endpoint }}</span>
              </div>
              <div class="kpi-box">
                <span class="kpi-label">调用模式</span>
                <strong class="kpi-val">{{ task.mode === 'sync' ? '同步' : '异步队列' }}</strong>
                <span class="kpi-sub">{{ statusLabelMap[task.status] || task.status }}</span>
              </div>
              <div class="kpi-box">
                <span class="kpi-label">耗时</span>
                <strong class="kpi-val">{{ task.elapsed_sec ?? 0 }}s</strong>
                <span class="kpi-sub">{{ formatTs(task.created_at) }}</span>
              </div>
              <div class="kpi-box">
                <span class="kpi-label">媒体状态</span>
                <strong class="kpi-val">
                  {{
                    !task.has_ephemeral_media
                      ? '已归档'
                      : task.media_available
                        ? '可下载'
                        : '已释放'
                  }}
                </strong>
                <span class="kpi-sub">节点 {{ (task.node_boot_id || 'local').slice(0, 8) }}</span>
              </div>
            </div>

            <!-- 2. 产物直接预览区 -->
            <section v-if="task.status === 'succeeded' && task.result" class="detail-section">
              <h4>产物预览</h4>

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
              <h4>执行时间线 ({{ task.timeline.length }})</h4>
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
              <h4>请求参数</h4>
              <MarkdownJsonBlock :value="task.request_details" lang="json" />
            </section>

            <section v-if="task.result" class="detail-section">
              <h4>返回结果</h4>
              <MarkdownJsonBlock :value="task.result" lang="json" />
            </section>

            <section
              v-if="task.vram_snapshot && Object.keys(task.vram_snapshot).length"
              class="detail-section"
            >
              <h4>显存与内存快照</h4>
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
  background: rgba(15, 23, 42, 0.44);
  backdrop-filter: blur(5px);
  -webkit-backdrop-filter: blur(5px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  animation: modalFadeIn 0.18s ease-out;
}

@keyframes modalFadeIn {
  from { opacity: 0; }
  to { opacity: 1; }
}

.modal-panel {
  width: min(940px, 100%);
  max-height: calc(100dvh - 48px);
  background: var(--bg-page);
  border-radius: 26px;
  border: 1px solid var(--border-soft);
  box-shadow: var(--shadow-modal);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  animation: modalPopIn 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

@keyframes modalPopIn {
  from { opacity: 0; transform: translateY(10px) scale(0.985); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 18px 24px;
  border-bottom: 1px solid var(--border-soft);
  background: var(--bg-page);
  flex-shrink: 0;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 13px;
  min-width: 0;
}

.modal-avatar {
  width: 42px;
  height: 42px;
  border-radius: 13px;
  background: var(--bg-panel);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.modal-logo {
  width: 26px;
  height: 26px;
  object-fit: contain;
}

.modal-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.modal-title {
  font-size: 17px;
  font-weight: 500;
  letter-spacing: -0.01em;
  color: var(--text-main);
}

.modal-close-btn {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: var(--bg-panel);
  color: var(--text-secondary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.modal-close-btn:hover {
  background: var(--bg-hover);
  color: var(--text-main);
}

.modal-tid {
  display: inline-block;
  margin-top: 3px;
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--text-secondary);
}

.modal-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 22px 24px 28px;
  display: flex;
  flex-direction: column;
  gap: 20px;
  background: var(--bg-page);
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

@media (max-width: 780px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.kpi-box {
  padding: 13px 15px;
  border-radius: var(--radius-md);
  background: var(--bg-panel);
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.kpi-label {
  font-size: 11.5px;
  color: var(--text-muted);
}

.kpi-val {
  font-size: 14px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-main);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kpi-sub {
  font-size: 11.5px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.detail-section h4 {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-main);
}

.preview-box {
  padding: 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}

.detail-video {
  max-width: 100%;
  max-height: 420px;
  border-radius: var(--radius-md);
  background: #0f1115;
  box-shadow: 0 6px 20px rgba(15, 23, 42, 0.14);
}

.flux-preview-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 14px;
}

.flux-preview-card {
  border: 1px solid var(--border-soft);
  border-radius: var(--radius-lg);
  padding: 12px;
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.detail-img {
  width: 100%;
  max-height: 280px;
  object-fit: contain;
  border-radius: var(--radius-md);
}

.flux-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--text-secondary);
}

.stems-preview {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.stem-row {
  padding: 14px 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.stem-row-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.full-audio {
  width: 100%;
  height: 38px;
}

.text-preview-card {
  padding: 16px 18px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  max-height: 240px;
  overflow-y: auto;
}

.preview-pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-sans);
  font-size: 14px;
  line-height: 1.7;
}

/* 老版连贯竖线 + 彩色发光圆点纵向时间线 */
.timeline-list {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: 16px 18px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
}

.tl-item {
  position: relative;
  padding-left: 24px;
  padding-bottom: 14px;
}

.tl-item:last-child {
  padding-bottom: 0;
}

.tl-item::before {
  content: "";
  position: absolute;
  left: 5px;
  top: 15px;
  bottom: 0;
  width: 1.5px;
  background: var(--border-strong);
}

.tl-item:last-child::before {
  display: none;
}

.tl-dot {
  position: absolute;
  left: 0;
  top: 5px;
  width: 11px;
  height: 11px;
  border-radius: 50%;
  background: var(--primary);
  box-shadow: 0 0 0 3px var(--primary-soft-bg);
}

.tl-dot.ok {
  background: #1e8e3e;
  box-shadow: 0 0 0 3px var(--ok-bg);
}

.tl-dot.warn {
  background: #f9ab00;
  box-shadow: 0 0 0 3px var(--warn-bg);
}

.tl-dot.err {
  background: #d93025;
  box-shadow: 0 0 0 3px var(--danger-bg);
}

.tl-content {
  min-width: 0;
}

.tl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 13px;
}

.tl-elapsed {
  padding: 1px 8px;
  border-radius: var(--radius-pill);
  background: var(--bg-page);
  border: 1px solid var(--border-soft);
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  font-size: 12px;
  color: var(--text-secondary);
}

.tl-msg {
  margin-top: 3px;
  font-size: 13px;
  line-height: 1.55;
  color: var(--text-secondary);
  word-break: break-word;
}

.loading-box {
  padding: 36px;
  text-align: center;
  color: var(--text-muted);
}

@media (max-width: 760px) {
  .modal-backdrop {
    padding: 10px;
  }

  .modal-panel {
    max-height: calc(100dvh - 20px);
    border-radius: 20px;
  }

  .modal-header,
  .modal-body {
    padding-left: 16px;
    padding-right: 16px;
  }
}
</style>
