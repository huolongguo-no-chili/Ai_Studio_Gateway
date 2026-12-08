<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import EphemeralMediaNotice from '@/components/EphemeralMediaNotice.vue'
import MediaPicker from '@/components/MediaPicker.vue'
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

const resultTab = ref<'text' | 'segments' | 'srt' | 'vtt'>('text')

const spec = computed(() => MODEL_SPECS[props.modelId])
const form = computed(() => ws.forms[props.modelId])
const mBag = computed(() => ws.media[props.modelId])
const task = computed(() => ws.currentTasks[props.modelId])
const modelStatus = computed(() => resStore.getModelStatus(props.modelId))
const isRunning = computed(() => ws.isModelTaskActive(props.modelId))

const asrText = computed(() => String(task.value?.result?.text || ''))
const srtText = computed(() => String(task.value?.result?.srt || ''))
const vttText = computed(() => String(task.value?.result?.vtt || ''))

const segmentsList = computed(() => {
  const segs = task.value?.result?.segments || task.value?.result?.alignments || task.value?.result?.timestamps
  return Array.isArray(segs)
    ? (segs as Array<{ start_time: number; end_time: number; text: string }>)
    : []
})

const stemsList = computed(() => {
  const stems = task.value?.result?.stems
  return Array.isArray(stems)
    ? (stems as Array<{ stem: string; filename: string; url?: string | null; format: string }>)
    : []
})

function onPickedAudio(entries: LocalMediaEntry[]): void {
  if (entries[0]) {
    mBag.value.audioEntry = entries[0]
    mBag.value.audioUrlInput = ''
  }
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
  <div class="audio-stage">
    <!-- 顶部：紧凑音视频源选择与试听栏 -->
    <div class="source-card">
      <div class="source-row">
        <MediaPicker
          compact
          :accept-mime="{
            'audio/*': ['.wav', '.mp3', '.flac', '.m4a', '.ogg'],
            'video/*': ['.mp4', '.mov', '.mkv', '.webm'],
          }"
          :label="mBag.audioEntry ? `已选: ${mBag.audioEntry.name}` : '选择本地音频 / 视频文件'"
          @picked="onPickedAudio"
        />

        <button
          v-if="mBag.audioEntry"
          type="button"
          class="clear-btn"
          @click="mBag.audioEntry = null"
        >
          移除文件
        </button>

        <input
          v-else
          v-model="mBag.audioUrlInput"
          type="text"
          class="m3-input url-input"
          placeholder="或粘贴公网音视频直链 URL (https://...)"
        />

        <audio
          v-if="mBag.audioEntry?.previewUrl"
          class="mini-audio"
          :src="mBag.audioEntry.previewUrl"
          controls
        ></audio>
      </div>

      <!-- Qwen3-Aligner 专属：已知台词/歌词原文输入 -->
      <div v-if="modelId === 'qwen3_aligner'" class="aligner-script-box">
        <div class="script-head">
          <span>已知台词 / 歌词原文（严守原词不重跑 ASR 改写）</span>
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
          class="m3-textarea"
          rows="2"
          placeholder="粘贴与音轨对应的完整台词或歌词原文..."
        ></textarea>
      </div>
    </div>

    <!-- 中部：独立内滚结果视口 -->
    <div class="result-card">
      <div class="result-head">
        <div v-if="modelId !== 'bs_roformer'" class="tab-group">
          <button
            type="button"
            class="tab-pill"
            :class="{ active: resultTab === 'text' }"
            @click="resultTab = 'text'"
          >
            转写正文
          </button>
          <button
            type="button"
            class="tab-pill"
            :class="{ active: resultTab === 'segments' }"
            @click="resultTab = 'segments'"
          >
            时间轴 ({{ segmentsList.length }})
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
        </div>
        <div v-else class="stem-head-title">
          分离音轨在线试听与即时下载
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
        <!-- 运行中 -->
        <div v-if="isRunning" class="center-state">
          <div class="spinner"></div>
          <div>{{ task?.progress?.stage || '正在处理音频推理...' }}</div>
          <div v-if="typeof task?.progress?.progress_pct === 'number'" class="pct-note">
            {{ Math.round(task.progress.progress_pct) }}%
          </div>
        </div>

        <!-- 成功态：BS-RoFormer 音轨分离 -->
        <template v-else-if="task?.status === 'succeeded' && modelId === 'bs_roformer'">
          <EphemeralMediaNotice
            v-if="task.media_available === false"
            :media-files="task.media_files"
          />
          <div v-else class="stems-grid">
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
                  立即下载音轨
                </a>
              </div>
              <audio v-if="stem.url" class="stem-player" :src="stem.url" controls></audio>
            </div>
          </div>
        </template>

        <!-- 成功态：ASR / Aligner 持久结构化文本与字幕 -->
        <template v-else-if="task?.status === 'succeeded' && task.result">
          <pre v-if="resultTab === 'text'" class="text-out">{{ asrText || '（无正文输出）' }}</pre>
          <div v-else-if="resultTab === 'segments'" class="seg-list">
            <div v-if="!segmentsList.length" class="muted-empty">
              本次请求未启用时间戳分段（可在右侧开启 with_timestamps 或选择 SRT/VTT 格式）。
            </div>
            <div v-for="(seg, idx) in segmentsList" :key="idx" class="seg-row">
              <span class="seg-time">
                {{ Number(seg.start_time).toFixed(2) }}s - {{ Number(seg.end_time).toFixed(2) }}s
              </span>
              <span class="seg-txt">{{ seg.text }}</span>
            </div>
          </div>
          <pre v-else-if="resultTab === 'srt'" class="text-out">{{ srtText || '（未生成 SRT 字幕）' }}</pre>
          <pre v-else class="text-out">{{ vttText || '（未生成 VTT 字幕）' }}</pre>
        </template>

        <!-- 失败态 -->
        <div v-else-if="task && (task.status === 'failed' || task.status === 'cancelled')" class="center-state">
          <span class="status-badge" :class="task.status">
            {{ task.status === 'cancelled' ? '任务已停止' : '执行失败' }}
          </span>
          <p class="err-text">{{ task.error?.message }}</p>
        </div>

        <!-- 空态 -->
        <div v-else class="center-state">
          <img :src="spec.logo" :alt="spec.shortName" class="empty-icon" />
          <p class="empty-hint">{{ spec.emptyHint }}</p>
        </div>
      </div>
    </div>

    <!-- 底部：固定操作坞 -->
    <div class="audio-dock">
      <div class="dock-note">
        <span v-if="modelId === 'qwen3_asr' && (form.with_timestamps || form.response_format === 'srt' || form.response_format === 'vtt')">
          提示：时间戳/字幕模式需要 Qwen3-ASR 与 Qwen3-Aligner 同时驻留显存
        </span>
        <span v-else-if="modelId === 'bs_roformer'">
          提示：分离出的音轨属于非结构化媒体，完成后请及时下载到本地
        </span>
        <span v-else>
          识别与时间轴结果将自动持久化归档至 PostgreSQL 数据库
        </span>
      </div>

      <button
        type="button"
        class="run-btn"
        :class="{
          stop: isRunning,
          unready: !isRunning && !modelStatus?.in_vram,
        }"
        data-testid="primary-run-btn"
        @click="handleAction"
      >
        <template v-if="isRunning">停止任务</template>
        <template v-else-if="!modelStatus?.in_vram">需先加载显存</template>
        <template v-else>{{ spec.actionLabel }}</template>
      </button>
    </div>
  </div>
</template>

<style scoped>
.audio-stage {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  gap: 12px;
  padding: 14px 16px;
}

.source-card {
  flex-shrink: 0;
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  padding: 10px 14px;
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.source-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.url-input {
  flex: 1;
  min-width: 220px;
  height: 32px;
}

.clear-btn {
  height: 28px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  background: var(--danger-bg);
  color: var(--danger);
  font-size: 12px;
  font-weight: 600;
}

.mini-audio {
  height: 32px;
  max-width: 280px;
}

.aligner-script-box {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.script-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
}

.mini-link {
  color: var(--primary);
  font-size: 12px;
  font-weight: 600;
}

.result-card {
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
  font-size: 12.5px;
  line-height: 1.65;
}

.seg-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.seg-row {
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--bg-subtle);
}

.seg-time {
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 600;
  color: var(--primary);
  white-space: nowrap;
}

.stems-grid {
  display: flex;
  flex-direction: column;
  gap: 12px;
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

.empty-hint {
  margin: 0;
  max-width: 460px;
  font-size: 13px;
}

.err-text {
  margin: 0;
  color: var(--danger);
}

.spinner {
  width: 30px;
  height: 30px;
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

.audio-dock {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
}

.dock-note {
  font-size: 12px;
  color: var(--text-muted);
}

.run-btn {
  width: 146px;
  height: 38px;
  flex-shrink: 0;
  border-radius: var(--radius-md);
  background: var(--primary);
  color: #ffffff;
  font-size: 13px;
  font-weight: 700;
}

.run-btn.stop {
  background: var(--danger);
}

.run-btn.unready {
  background: #dbe4f3;
  color: #3f5270;
}
</style>
