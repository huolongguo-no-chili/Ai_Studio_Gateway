<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import MarkdownJsonBlock from '@/components/common/MarkdownJsonBlock.vue'
import MediaPicker from '@/components/common/MediaPicker.vue'
import EphemeralMediaNotice from '@/components/stage/EphemeralMediaNotice.vue'
import { MODEL_SPECS } from '@/specs/models'
import { useConnectionStore } from '@/stores/connection'
import { useResourcesStore } from '@/stores/resources'
import { useWorkspaceStore } from '@/stores/workspace'
import type { LocalMediaEntry } from '@/types/gateway'

const props = defineProps<{
  modelId: 'qwen3_asr' | 'qwen3_aligner' | 'bs_roformer'
}>()

const router = useRouter()
const conn = useConnectionStore()
const resStore = useResourcesStore()
const ws = useWorkspaceStore()

const resultTab = ref<'text' | 'tokens' | 'srt' | 'vtt' | 'json'>('text')

const spec = computed(() => MODEL_SPECS[props.modelId])
const form = computed(() => ws.forms[props.modelId])
const mBag = computed(() => ws.media[props.modelId])
const task = computed(() => ws.currentTasks[props.modelId])
const modelStatus = computed(() => resStore.getModelStatus(props.modelId))
const isRunning = computed(() => ws.isModelTaskActive(props.modelId))

const asrText = computed(() => String(task.value?.result?.text || ''))
const srtText = computed(() => String(task.value?.result?.srt || ''))
const vttText = computed(() => String(task.value?.result?.vtt || ''))

const tokenChips = computed(() => {
  const raw =
    task.value?.result?.alignments ||
    task.value?.result?.timestamps ||
    task.value?.result?.segments
  return Array.isArray(raw)
    ? (raw as Array<{ start_time: number; end_time: number; text: string }>)
    : []
})

const stemsList = computed(() => {
  const stems = task.value?.result?.stems
  return Array.isArray(stems)
    ? (stems as Array<{ stem: string; filename: string; url?: string | null; format: string }>)
    : []
})

watch(
  () => [task.value?.task_id, task.value?.status] as const,
  ([, status]) => {
    if (status !== 'succeeded' || props.modelId === 'bs_roformer') return
    const fmt = String(form.value.response_format || 'json')
    if (fmt === 'srt' && srtText.value) {
      resultTab.value = 'srt'
    } else if (fmt === 'vtt' && vttText.value) {
      resultTab.value = 'vtt'
    } else if (fmt === 'json') {
      resultTab.value = 'json'
    } else {
      resultTab.value = 'text'
    }
  },
)

function onPickedAudio(entries: LocalMediaEntry[]): void {
  if (entries[0]) {
    mBag.value.audioEntry = entries[0]
    mBag.value.audioUrlInput = entries[0].urlRef || ''
  }
}

function clearAudio(): void {
  mBag.value.audioEntry = null
  mBag.value.audioUrlInput = ''
}

function downloadSubtitles(content: string, ext: 'srt' | 'vtt' | 'txt'): void {
  if (!content) return
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${props.modelId}_output.${ext}`
  a.click()
  URL.revokeObjectURL(url)
}

function sendTextToTranslate(useSrt: boolean): void {
  const txt = useSrt && srtText.value ? srtText.value : asrText.value
  if (!txt) return
  ws.pipeTextToTranslator(txt, useSrt && Boolean(srtText.value))
  conn.notify('已将识别文本送入 Hy-MT3 翻译工作台', 'ok')
  void router.push('/models/hy_mt3')
}

function sendAsrToAligner(): void {
  if (!asrText.value) return
  ws.pipeAsrToAligner(asrText.value)
  conn.notify('已将音频与文本送入 Qwen3-Aligner 强制对齐工作台', 'ok')
  void router.push('/models/qwen3_aligner')
}

function handleAction(): void {
  if (isRunning.value) {
    void ws.stopActiveTask(props.modelId)
    return
  }
  if (!modelStatus.value?.in_vram) {
    conn.notify(`请先通过顶栏胶囊将 ${spec.value.shortName} 加载至 GPU 显存`, 'warn')
    return
  }
  void ws.runModel(props.modelId)
}
</script>

<template>
  <div class="stage-shell">
    <!-- 1. 上方结果视窗 ResultViewport (与视觉、翻译完全统一的顶部结果区) -->
    <div class="result-viewport" data-testid="result-viewport">
      <div class="result-head">
        <div v-if="modelId !== 'bs_roformer'" class="tab-group">
          <button
            type="button"
            class="tab-pill"
            :class="{ active: resultTab === 'text' }"
            @click="resultTab = 'text'"
          >
            识别正文
          </button>
          <button
            type="button"
            class="tab-pill"
            :class="{ active: resultTab === 'tokens' }"
            @click="resultTab = 'tokens'"
          >
            词级时间轴 ({{ tokenChips.length }})
          </button>
          <button
            type="button"
            class="tab-pill"
            :class="{ active: resultTab === 'srt' }"
            @click="resultTab = 'srt'"
          >
            SRT 字幕
          </button>
          <button
            type="button"
            class="tab-pill"
            :class="{ active: resultTab === 'vtt' }"
            @click="resultTab = 'vtt'"
          >
            VTT 字幕
          </button>
          <button
            type="button"
            class="tab-pill"
            :class="{ active: resultTab === 'json' }"
            @click="resultTab = 'json'"
          >
            JSON 结构
          </button>
        </div>
        <div v-else class="stem-head-title">
          双轨音频分离在线试听与及时下载
        </div>

        <div class="result-actions">
          <template v-if="task?.status === 'succeeded' && modelId !== 'bs_roformer'">
            <button
              v-if="srtText"
              type="button"
              class="btn-pill"
              @click="downloadSubtitles(srtText, 'srt')"
            >
              下载 SRT
            </button>
            <button
              v-if="asrText"
              type="button"
              class="btn-pill"
              @click="sendTextToTranslate(Boolean(srtText))"
            >
              送入翻译
            </button>
            <button
              v-if="modelId === 'qwen3_asr' && asrText"
              type="button"
              class="btn-pill"
              @click="sendAsrToAligner"
            >
              送入强制对齐
            </button>
          </template>
          <button
            v-if="task && task.task_id !== 'sync_local'"
            type="button"
            class="btn-pill"
            @click="ws.openTaskDetail(task.task_id)"
          >
            任务详情
          </button>
        </div>
      </div>

      <div class="result-scroll">
        <div v-if="isRunning" class="center-state">
          <div class="spinner"></div>
          <div class="state-title">{{ task?.progress?.stage || '正在处理音频推理...' }}</div>
        </div>

        <!-- BS-RoFormer 双轨音轨结果 -->
        <template v-else-if="task?.status === 'succeeded' && modelId === 'bs_roformer'">
          <EphemeralMediaNotice
            v-if="task.media_available === false"
            :media-files="task.media_files"
          />
          <div v-else class="stems-grid">
            <div class="ephemeral-banner">
              提示：分离出的音轨文件不写入 PostgreSQL 数据库，请在当前算力会话有效期内及时下载。
            </div>
            <div v-for="stem in stemsList" :key="stem.filename" class="stem-item">
              <div class="stem-top">
                <div>
                  <span class="stem-badge">{{ stem.stem }}</span>
                  <code class="stem-file">{{ stem.filename }}</code>
                </div>
                <a
                  v-if="stem.url"
                  class="btn-pill primary"
                  :href="stem.url"
                  :download="stem.filename"
                  target="_blank"
                  rel="noopener"
                >
                  及时下载音轨
                </a>
              </div>
              <audio v-if="stem.url" class="stem-player" :src="stem.url" controls></audio>
            </div>
          </div>
        </template>

        <!-- ASR / Aligner 结构化结果 -->
        <template v-else-if="task?.status === 'succeeded' && task.result">
          <pre v-if="resultTab === 'text'" class="text-out">{{ asrText || '（无正文输出）' }}</pre>
          <div v-else-if="resultTab === 'tokens'" class="tokens-cloud">
            <div v-if="!tokenChips.length" class="muted-empty">
              本次请求未启用时间戳（可在右侧开启 with_timestamps 或选择 SRT/VTT 格式）。
            </div>
            <div v-for="(tok, idx) in tokenChips" :key="idx" class="token-chip">
              <span class="tok-word">{{ tok.text }}</span>
              <span class="tok-time">{{ Number(tok.start_time).toFixed(2) }}s-{{ Number(tok.end_time).toFixed(2) }}s</span>
            </div>
          </div>
          <pre v-else-if="resultTab === 'srt'" class="text-out">{{ srtText || '（未生成 SRT 字幕）' }}</pre>
          <pre v-else-if="resultTab === 'vtt'" class="text-out">{{ vttText || '（未生成 VTT 字幕）' }}</pre>
          <MarkdownJsonBlock v-else :value="task.result" lang="json" />
        </template>

        <!-- 失败态 -->
        <div v-else-if="task && (task.status === 'failed' || task.status === 'cancelled')" class="center-state">
          <span class="status-badge" :class="task.status">
            {{ task.status === 'cancelled' ? '任务已手动停止' : '执行失败' }}
          </span>
          <p class="err-text">{{ task.error?.message }}</p>
        </div>

        <!-- 空态 -->
        <div v-else class="center-state">
          <img :src="spec.logo" :alt="spec.shortName" class="empty-icon" />
          <h3 class="empty-title">{{ spec.shortName }} · {{ spec.tag }}</h3>
          <p class="empty-hint">{{ spec.emptyHint }}</p>
        </div>
      </div>
    </div>

    <!-- 2. 下方固定吸底输入坞 ComposerDock：紧凑拖拽/本地/URL/Base64 音频选择条 (+ Aligner 限高台词框) + 右下角定宽运行/停止按钮 -->
    <div class="composer-dock" data-testid="composer-dock">
      <div class="audio-source-bar">
        <div class="source-left">
          <MediaPicker
            :accept-mime="{
              'audio/*': ['.wav', '.mp3', '.flac', '.m4a', '.ogg'],
              'video/*': ['.mp4', '.mov', '.mkv', '.webm'],
            }"
            :label="mBag.audioEntry ? `已选: ${mBag.audioEntry.name}` : '拖入或选择本地音视频'"
            url-placeholder="粘贴音频/视频 https:// 直链或 data:audio/...;base64,..."
            @picked="onPickedAudio"
          />

          <button
            v-if="mBag.audioEntry"
            type="button"
            class="clear-btn"
            @click="clearAudio"
          >
            移除音频
          </button>

          <audio
            v-if="mBag.audioEntry?.previewUrl"
            class="mini-audio"
            :src="mBag.audioEntry.previewUrl"
            controls
          ></audio>

          <span
            v-if="modelId === 'qwen3_asr' && (form.with_timestamps || form.response_format === 'srt' || form.response_format === 'vtt')"
            class="dep-tip"
          >
            需同时加载 Aligner 显存
          </span>
        </div>

        <!-- ASR / RoFormer 单行坞直接放置右下角主执行按钮 -->
        <button
          v-if="modelId !== 'qwen3_aligner'"
          type="button"
          class="primary-exec-btn"
          :class="{
            'is-stop': isRunning,
            'is-unready': !isRunning && !modelStatus?.in_vram,
          }"
          data-testid="primary-run-btn"
          @click="handleAction"
        >
          {{ ws.getRunButtonLabel(modelId, Boolean(modelStatus?.in_vram)) }}
        </button>
      </div>

      <!-- Qwen3-Aligner 专属：吸底限高台词输入框 + 右下角主执行按钮 -->
      <div v-if="modelId === 'qwen3_aligner'" class="aligner-exec-row">
        <div class="aligner-input-wrap">
          <div class="script-head">
            <span>已知台词 / 歌词原文（严守原词不改写）</span>
            <button
              v-if="spec.starters.length"
              type="button"
              class="mini-link"
              @click="form.text = spec.starters[0].text"
            >
              填入示例台词
            </button>
          </div>
          <textarea
            v-model="form.text as string"
            class="aligner-textarea"
            rows="2"
            placeholder="粘贴与音轨对应的完整台词或歌词原文（Ctrl + Enter 开始对齐）..."
            @keydown.ctrl.enter.prevent="handleAction"
          ></textarea>
        </div>

        <button
          type="button"
          class="primary-exec-btn"
          :class="{
            'is-stop': isRunning,
            'is-unready': !isRunning && !modelStatus?.in_vram,
          }"
          data-testid="primary-run-btn"
          @click="handleAction"
        >
          {{ ws.getRunButtonLabel(modelId, Boolean(modelStatus?.in_vram)) }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stage-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  gap: 12px;
  padding: 14px 16px;
}

.result-viewport {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}

.result-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 14px;
  border-bottom: 1px solid var(--border-light);
  background: var(--bg-subtle);
  flex-shrink: 0;
}

.stem-head-title {
  font-size: 13px;
  font-weight: 700;
}

.tab-group,
.result-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.tab-pill {
  height: 28px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
}

.tab-pill.active {
  background: var(--primary-soft-bg);
  color: var(--primary);
}

.result-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 16px;
}

.text-out {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.65;
}

.tokens-cloud {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.token-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 8px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
}

.tok-word {
  font-size: 13px;
  font-weight: 600;
}

.tok-time {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--primary);
}

.stems-grid {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.ephemeral-banner {
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: var(--warn-bg);
  color: var(--warn);
  font-size: 12px;
  font-weight: 600;
}

.stem-item {
  padding: 12px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.stem-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.stem-badge {
  display: inline-block;
  padding: 2px 9px;
  margin-right: 8px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 12px;
  font-weight: 700;
}

.stem-file {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-secondary);
}

.stem-player {
  width: 100%;
  height: 36px;
}

.center-state {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  text-align: center;
  color: var(--text-muted);
}

.empty-icon {
  width: 40px;
  height: 40px;
  object-fit: contain;
}

.empty-title {
  margin: 4px 0 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--text-main);
}

.empty-hint {
  margin: 0;
  max-width: 460px;
  font-size: 13px;
}

.state-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--text-main);
}

.err-text {
  margin: 0;
  color: var(--danger);
}

.spinner {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: 3px solid var(--primary-soft);
  border-top-color: var(--primary);
  animation: spin 0.9s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.composer-dock {
  flex-shrink: 0;
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  padding: 10px 12px;
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.audio-source-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.source-left {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.clear-btn {
  height: 26px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  background: var(--danger-bg);
  color: var(--danger);
  font-size: 11.5px;
  font-weight: 600;
}

.mini-audio {
  height: 30px;
  max-width: 240px;
}

.dep-tip {
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  background: var(--warn-bg);
  color: var(--warn);
  font-size: 11px;
  font-weight: 600;
}

.aligner-exec-row {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}

.aligner-input-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.script-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-secondary);
}

.mini-link {
  color: var(--primary);
  font-size: 11.5px;
  font-weight: 600;
}

.aligner-textarea {
  width: 100%;
  min-height: 48px;
  max-height: 88px;
  overflow-y: auto;
  resize: none;
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  padding: 7px 10px;
  font-size: 12.5px;
  background: var(--bg-subtle);
}

.aligner-textarea:focus {
  outline: none;
  background: var(--bg-surface);
  border-color: var(--primary);
}
</style>
