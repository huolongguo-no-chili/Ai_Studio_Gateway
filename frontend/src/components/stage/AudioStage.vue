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
  const [picked, ...dropped] = entries
  if (picked) {
    const prevUrl = mBag.value.audioEntry?.previewUrl
    mBag.value.audioEntry = picked
    mBag.value.audioUrlInput = picked.urlRef || ''
    ws.revokeUnusedBlobUrl(prevUrl)
  }
  for (const item of dropped) ws.revokeUnusedBlobUrl(item.previewUrl)
}

function clearAudio(): void {
  const prevUrl = mBag.value.audioEntry?.previewUrl
  mBag.value.audioEntry = null
  mBag.value.audioUrlInput = ''
  ws.revokeUnusedBlobUrl(prevUrl)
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
  <!-- 老版音视频流式布局：上方输入卡（文件 / 台词 / 运行）+ 下方紧接结果 -->
  <div class="stage-shell">
    <div class="flow-shell">
      <section class="audio-input-card" data-testid="composer-dock">
        <MediaPicker
          variant="card"
          placement="down"
          :accept-mime="{
            'audio/*': ['.wav', '.mp3', '.flac', '.m4a', '.ogg'],
            'video/*': ['.mp4', '.mov', '.mkv', '.webm'],
          }"
          :label="mBag.audioEntry ? mBag.audioEntry.name : '点击选择音频 / 视频，或直接拖拽到此处'"
          :sub="mBag.audioEntry ? '已就绪，可重新选择替换' : 'WAV · MP3 · FLAC · M4A · MP4 · MOV'"
          url-placeholder="粘贴音频/视频 https:// 直链或 data:audio/...;base64,..."
          @picked="onPickedAudio"
        />

        <div v-if="mBag.audioEntry" class="selected-row">
          <audio
            v-if="mBag.audioEntry.previewUrl"
            class="preview-audio"
            :src="mBag.audioEntry.previewUrl"
            controls
          ></audio>
          <button type="button" class="ghost-btn danger" @click="clearAudio">移除</button>
        </div>

        <!-- Qwen3-Aligner 专属：已知台词输入框 -->
        <div v-if="modelId === 'qwen3_aligner'" class="aligner-box">
          <div class="script-head">
            <span>台词 / 歌词原文</span>
            <button
              v-if="spec.starters.length && !form.text"
              type="button"
              class="mini-link"
              @click="form.text = spec.starters[0].text"
            >
              填入示例
            </button>
          </div>
          <textarea
            v-model="form.text as string"
            class="aligner-textarea"
            rows="3"
            placeholder="粘贴与上方音视频对应的已知文本，模型将严格保持原词（Ctrl + Enter 开始对齐）"
            @keydown.ctrl.enter.prevent="handleAction"
          ></textarea>
        </div>

        <div class="card-bar">
          <span
            v-if="modelId === 'qwen3_asr' && (form.with_timestamps || form.response_format === 'srt' || form.response_format === 'vtt')"
            class="dep-tip"
          >
            需同时加载 Aligner 显存
          </span>
          <span v-else></span>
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
      </section>

      <!-- 下方结果区 -->
      <section class="result-viewport" data-testid="result-viewport">
        <div v-if="task?.status === 'succeeded'" class="result-head">
          <div v-if="modelId !== 'bs_roformer'" class="tab-group">
            <button
              type="button"
              class="tab-pill"
              :class="{ active: resultTab === 'text' }"
              @click="resultTab = 'text'"
            >
              正文
            </button>
            <button
              type="button"
              class="tab-pill"
              :class="{ active: resultTab === 'tokens' }"
              @click="resultTab = 'tokens'"
            >
              时间轴 ({{ tokenChips.length }})
            </button>
            <button
              type="button"
              class="tab-pill"
              :class="{ active: resultTab === 'srt' }"
              @click="resultTab = 'srt'"
            >
              SRT
            </button>
            <button
              type="button"
              class="tab-pill"
              :class="{ active: resultTab === 'vtt' }"
              @click="resultTab = 'vtt'"
            >
              VTT
            </button>
            <button
              type="button"
              class="tab-pill"
              :class="{ active: resultTab === 'json' }"
              @click="resultTab = 'json'"
            >
              JSON
            </button>
          </div>
          <span v-else class="status-badge succeeded">已完成 · {{ task.elapsed_sec ?? 0 }}s</span>

          <div class="result-actions">
            <template v-if="modelId !== 'bs_roformer'">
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
                强制对齐
              </button>
            </template>
            <button
              v-if="task && task.task_id !== 'sync_local'"
              type="button"
              class="btn-pill"
              @click="ws.openTaskDetail(task.task_id)"
            >
              详情
            </button>
          </div>
        </div>

        <div v-if="isRunning" class="flow-hint-card">
          <div class="gemini-loader-bar"></div>
          <div class="state-title">{{ task?.progress?.stage || '正在处理音频...' }}</div>
        </div>

        <!-- BS-RoFormer 双轨音轨结果 -->
        <template v-else-if="task?.status === 'succeeded' && modelId === 'bs_roformer'">
          <EphemeralMediaNotice
            v-if="task.media_available === false"
            :media-files="task.media_files"
          />
          <div v-else class="stems-grid">
            <div v-for="stem in stemsList" :key="stem.filename" class="stem-item">
              <div class="stem-top">
                <div class="stem-meta">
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
                  下载音轨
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
              本次未启用时间戳，可在右侧开启后重新识别。
            </div>
            <div v-for="(tok, idx) in tokenChips" :key="idx" class="token-chip">
              <span class="tok-word">{{ tok.text }}</span>
              <span class="tok-time">{{ Number(tok.start_time).toFixed(2) }}s-{{ Number(tok.end_time).toFixed(2) }}s</span>
            </div>
          </div>
          <pre v-else-if="resultTab === 'srt'" class="text-out mono">{{ srtText || '（未生成 SRT 字幕）' }}</pre>
          <pre v-else-if="resultTab === 'vtt'" class="text-out mono">{{ vttText || '（未生成 VTT 字幕）' }}</pre>
          <MarkdownJsonBlock v-else :value="task.result" lang="json" />
        </template>

        <!-- 失败态 -->
        <div v-else-if="task && (task.status === 'failed' || task.status === 'cancelled')" class="flow-hint-card">
          <span class="status-badge" :class="task.status">
            {{ task.status === 'cancelled' ? '任务已手动停止' : '执行失败' }}
          </span>
          <p v-if="task.error?.message" class="err-text">{{ task.error?.message }}</p>
          <button
            v-if="task.task_id !== 'sync_local'"
            type="button"
            class="btn-pill"
            @click="ws.openTaskDetail(task.task_id)"
          >
            查看详情
          </button>
        </div>

        <!-- 空态：准备就绪提示卡 -->
        <div v-else class="flow-hint-card">
          <img :src="spec.logo" :alt="spec.shortName" class="hint-logo" />
          <div class="hint-title">准备就绪</div>
          <p class="empty-hint">{{ spec.emptyHint }}</p>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.stage-shell {
  height: 100%;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  background: var(--bg-page);
  padding: 24px 28px 28px;
}

.flow-shell {
  max-width: 860px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

/* 上方输入卡：#f0f4f9 大圆角，聚焦变白 + 柔和蓝晕 */
.audio-input-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px 20px 16px;
  border-radius: var(--radius-xl);
  background: var(--bg-panel);
  box-shadow: var(--shadow-float);
  transition: background-color 0.16s ease, box-shadow 0.16s ease;
}

.audio-input-card:focus-within {
  background: var(--bg-page);
  box-shadow: var(--shadow-focus);
}

.selected-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.preview-audio {
  flex: 1;
  min-width: 0;
  height: 36px;
}

.ghost-btn {
  height: 30px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  background: var(--bg-page);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  white-space: nowrap;
  flex-shrink: 0;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.ghost-btn.danger:hover {
  background: var(--danger-bg);
  color: var(--danger);
}

.aligner-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  background: var(--bg-page);
  border: 1px solid var(--border-soft);
  transition: border-color 0.14s ease, box-shadow 0.14s ease;
}

.aligner-box:focus-within {
  border-color: var(--primary);
  box-shadow: 0 0 0 3px var(--primary-soft-bg);
}

.script-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-main);
}

.script-head > span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mini-link {
  flex-shrink: 0;
  white-space: nowrap;
  color: var(--primary);
  font-size: 12.5px;
  font-weight: 500;
}

.mini-link:hover {
  text-decoration: underline;
}

.aligner-textarea {
  width: 100%;
  min-height: 84px;
  max-height: 220px;
  overflow-y: auto;
  resize: vertical;
  border: none;
  outline: none;
  padding: 0;
  font-size: 14.5px;
  line-height: 1.65;
  color: var(--text-main);
  background: transparent;
}

.aligner-textarea::placeholder {
  color: #80868b;
}

.card-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.dep-tip {
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  background: var(--warn-bg);
  color: var(--warn);
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}

/* 下方结果区 */
.result-viewport {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.result-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.tab-group {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
}

.result-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.tab-pill {
  height: 30px;
  padding: 0 13px;
  border-radius: var(--radius-pill);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
  white-space: nowrap;
  transition: background-color 0.14s ease, color 0.14s ease, box-shadow 0.14s ease;
}

.tab-pill:hover:not(.active) {
  color: var(--text-main);
}

.tab-pill.active {
  background: var(--bg-page);
  color: var(--primary);
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.flow-hint-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 200px;
  padding: 28px 24px;
  border-radius: var(--radius-lg);
  border: 1px dashed var(--border-strong);
  background: var(--bg-subtle);
  text-align: center;
}

.hint-logo {
  width: 36px;
  height: 36px;
  object-fit: contain;
}

.hint-title {
  font-size: 15px;
  font-weight: 500;
  color: var(--text-main);
}

.empty-hint {
  margin: 0;
  max-width: 480px;
  font-size: 13.5px;
  color: var(--text-muted);
}

.state-title {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-main);
}

.err-text {
  margin: 0;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: var(--danger-bg);
  font-size: 13.5px;
  color: var(--danger);
  max-width: 100%;
  word-break: break-word;
}

.text-out {
  margin: 0;
  padding: 18px 20px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-sans);
  font-size: 15px;
  line-height: 1.75;
  color: var(--text-main);
}

.text-out.mono {
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.65;
}

.tokens-cloud {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  max-height: 360px;
  overflow-y: auto;
  padding: 14px;
  border-radius: var(--radius-lg);
  background: var(--bg-subtle);
  border: 1px solid var(--border-soft);
}

.muted-empty {
  font-size: 13px;
  color: var(--text-muted);
}

.token-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 8px;
  background: var(--bg-page);
  border: 1px solid var(--border-soft);
}

.tok-word {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text-main);
}

.tok-time {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--primary);
}

.stems-grid {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.stem-item {
  padding: 16px 18px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.stem-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.stem-meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}

.stem-badge {
  display: inline-block;
  padding: 3px 11px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 12px;
  font-weight: 500;
}

.stem-file {
  font-family: var(--font-mono);
  font-size: 12.5px;
  color: var(--text-secondary);
  word-break: break-all;
}

.stem-player {
  width: 100%;
  height: 40px;
}

@media (max-width: 760px) {
  .stage-shell {
    padding: 14px 12px 18px;
  }

  .audio-input-card {
    padding: 14px 14px 12px;
  }
}
</style>
