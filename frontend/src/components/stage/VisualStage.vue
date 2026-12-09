<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import MediaPicker from '@/components/common/MediaPicker.vue'
import EphemeralMediaNotice from '@/components/stage/EphemeralMediaNotice.vue'
import { MODEL_SPECS } from '@/specs/models'
import { useConnectionStore } from '@/stores/connection'
import { useResourcesStore } from '@/stores/resources'
import { useWorkspaceStore } from '@/stores/workspace'
import type { LocalMediaEntry } from '@/types/gateway'

const props = defineProps<{
  modelId: 'minimax_h3' | 'flux3_klein'
}>()

const router = useRouter()
const conn = useConnectionStore()
const resStore = useResourcesStore()
const ws = useWorkspaceStore()

const activeImgIdx = ref(0)

const spec = computed(() => MODEL_SPECS[props.modelId])
const form = computed(() => ws.forms[props.modelId])
const mBag = computed(() => ws.media[props.modelId])
const task = computed(() => ws.currentTasks[props.modelId])
const modelStatus = computed(() => resStore.getModelStatus(props.modelId))
const isRunning = computed(() => ws.isModelTaskActive(props.modelId))

watch(
  () => task.value?.task_id,
  () => {
    activeImgIdx.value = 0
  },
)

const fluxImages = computed(() => {
  const imgs = task.value?.result?.images
  return Array.isArray(imgs) ? (imgs as Array<Record<string, unknown>>) : []
})

const currentFluxImage = computed(() => fluxImages.value[activeImgIdx.value] || null)

const videoUrl = computed(() => {
  const u = task.value?.result?.url
  return typeof u === 'string' && u ? u : ''
})

function onPickFirstFrame(entries: LocalMediaEntry[]): void {
  if (entries[0]) mBag.value.firstFrame = entries[0]
}

function onPickLastFrame(entries: LocalMediaEntry[]): void {
  if (entries[0]) mBag.value.lastFrame = entries[0]
}

function onPickRefs(entries: LocalMediaEntry[]): void {
  const remain = 10 - mBag.value.referenceImages.length
  if (remain <= 0) {
    conn.notify('参考图最多支持 10 张', 'warn')
    return
  }
  mBag.value.referenceImages.push(...entries.slice(0, remain))
}

function removeRef(id: string): void {
  mBag.value.referenceImages = mBag.value.referenceImages.filter((r) => r.id !== id)
}

function sendToMiniMax(url: string, filename: string): void {
  ws.pipeImageToMiniMaxFirstFrame(url, filename)
  conn.notify('已将该图像设为 MiniMax-H3 首帧锚点', 'ok')
  void router.push('/models/minimax_h3')
}

function addAsFluxRef(url: string, filename: string): void {
  ws.pipeImageToFluxReference(url, filename)
  conn.notify('已加入下方参考图队列', 'ok')
}

function handlePrimaryAction(): void {
  if (isRunning.value) {
    void ws.stopActiveTask(props.modelId)
    return
  }
  if (!modelStatus.value?.in_vram) {
    conn.notify('请先通过顶栏胶囊将模型入驻内存并加载至 GPU 显存', 'warn')
    return
  }
  void ws.runModel(props.modelId)
}
</script>

<template>
  <div class="stage-shell">
    <!-- 1. 上方结果视窗 ResultViewport (纯白居中聚焦画布，object-fit: contain 一屏看全) -->
    <div class="result-viewport" data-testid="result-viewport">
      <!-- 运行 / 排队态：Gemini 三色流光条 -->
      <div v-if="task && (task.status === 'queued' || task.status === 'running')" class="state-box">
        <div class="empty-logo-ring">
          <img :src="spec.logo" :alt="spec.shortName" class="empty-logo" />
        </div>
        <div class="gemini-loader-bar"></div>
        <div class="state-title">
          {{ task.status === 'queued' ? '正在等待单卡执行权...' : task.progress?.stage || 'GPU 正在渲染中...' }}
        </div>
        <div v-if="typeof task.progress?.progress_pct === 'number'" class="inline-prog-track">
          <div class="inline-prog-fill" :style="{ width: `${task.progress.progress_pct}%` }"></div>
        </div>
        <div class="state-meta">
          <span v-if="typeof task.progress?.progress_pct === 'number'">
            进度 {{ Math.round(task.progress.progress_pct) }}% ·
          </span>
          <span class="timer-mono">{{ task.elapsed_sec ?? 0 }}s</span>
          <button type="button" class="text-link" @click="ws.openTaskDetail(task.task_id)">
            查看任务详情
          </button>
        </div>
      </div>

      <!-- 成功态 -->
      <div v-else-if="task && task.status === 'succeeded' && task.result" class="media-canvas-wrap">
        <div class="media-toolbar">
          <div class="meta-pills">
            <span class="status-badge succeeded">已完成 · {{ task.elapsed_sec ?? 0 }}s</span>
            <span v-if="modelId === 'minimax_h3' && task.result.width" class="info-chip">
              {{ task.result.width }}×{{ task.result.height }} · {{ task.result.frame_length }}帧
            </span>
            <span v-else-if="currentFluxImage" class="info-chip">
              {{ currentFluxImage.width }}×{{ currentFluxImage.height }} · Seed {{ currentFluxImage.seed }}
            </span>
          </div>

          <div class="toolbar-actions">
            <template v-if="task.media_available !== false">
              <a
                v-if="modelId === 'minimax_h3' && videoUrl"
                class="btn-pill primary"
                :href="videoUrl"
                :download="String(task.result.filename || 'minimax_h3.mp4')"
                target="_blank"
                rel="noopener"
              >
                下载视频
              </a>
              <template v-else-if="currentFluxImage && typeof currentFluxImage.url === 'string'">
                <button
                  type="button"
                  class="btn-pill"
                  @click="addAsFluxRef(String(currentFluxImage.url), String(currentFluxImage.filename || 'ref.png'))"
                >
                  设为参考图
                </button>
                <button
                  type="button"
                  class="btn-pill"
                  @click="sendToMiniMax(String(currentFluxImage.url), String(currentFluxImage.filename || 'first.png'))"
                >
                  送入 H3 首帧
                </button>
                <a
                  class="btn-pill primary"
                  :href="String(currentFluxImage.url)"
                  :download="String(currentFluxImage.filename || 'flux3.png')"
                  target="_blank"
                  rel="noopener"
                >
                  下载原图
                </a>
              </template>
            </template>
            <button
              v-if="task.task_id !== 'sync_local'"
              type="button"
              class="btn-pill"
              @click="ws.openTaskDetail(task.task_id)"
            >
              详情
            </button>
          </div>
        </div>

        <div class="media-frame">
          <EphemeralMediaNotice
            v-if="task.media_available === false"
            :media-files="task.media_files"
          />
          <video
            v-else-if="modelId === 'minimax_h3' && videoUrl"
            :key="videoUrl"
            class="fitted-media"
            :src="videoUrl"
            controls
            playsinline
          ></video>
          <img
            v-else-if="currentFluxImage && currentFluxImage.url"
            class="fitted-media"
            :src="String(currentFluxImage.url)"
            :alt="String(currentFluxImage.filename || 'generated')"
          />
        </div>

        <div v-if="fluxImages.length > 1 && task.media_available !== false" class="thumb-strip">
          <button
            v-for="(img, idx) in fluxImages"
            :key="idx"
            type="button"
            class="thumb-item"
            :class="{ active: activeImgIdx === idx }"
            @click="activeImgIdx = idx"
          >
            第 {{ idx + 1 }} 张
          </button>
        </div>
      </div>

      <!-- 失败或已取消态 -->
      <div v-else-if="task && (task.status === 'failed' || task.status === 'cancelled')" class="state-box">
        <span class="status-badge" :class="task.status">
          {{ task.status === 'cancelled' ? '任务已手动停止' : '推理未成功完成' }}
        </span>
        <p class="err-msg">{{ task.error?.message || '可调整参数后重新提交' }}</p>
        <button type="button" class="btn-pill" @click="ws.openTaskDetail(task.task_id)">
          查看详细日志
        </button>
      </div>

      <!-- 空态：Gemini 签名渐变欢迎 + 柔和灵感示例胶囊 -->
      <div v-else class="empty-stage">
        <div class="empty-logo-ring">
          <img :src="spec.logo" :alt="spec.shortName" class="empty-logo" />
        </div>
        <h3 class="empty-title">{{ spec.shortName }}</h3>
        <p class="empty-desc">{{ spec.emptyHint }}</p>
        <div v-if="spec.starters.length" class="starter-chips">
          <button
            v-for="st in spec.starters"
            :key="st.title"
            type="button"
            class="starter-btn"
            @click="form.prompt = st.text"
          >
            {{ st.title }}
          </button>
        </div>
      </div>
    </div>

    <!-- 2. 下方 Gemini 悬浮大圆角创作坞 ComposerDock -->
    <div class="composer-dock" data-testid="composer-dock">
      <div class="composer-card">
        <div v-if="modelId === 'minimax_h3'" class="attach-strip">
          <div class="frame-slot">
            <MediaPicker
              :accept-mime="{ 'image/*': ['.png', '.jpg', '.jpeg', '.webp'] }"
              :label="mBag.firstFrame ? `首帧: ${mBag.firstFrame.name}` : '首帧图 (可选)'"
              @picked="onPickFirstFrame"
            />
            <span v-if="mBag.firstFrame" class="chip-preview">
              <img v-if="mBag.firstFrame.previewUrl" :src="mBag.firstFrame.previewUrl" alt="" class="chip-thumb" />
              <button type="button" class="clear-tag" @click="mBag.firstFrame = null">移除</button>
            </span>
          </div>

          <div class="frame-slot">
            <MediaPicker
              :accept-mime="{ 'image/*': ['.png', '.jpg', '.jpeg', '.webp'] }"
              :label="mBag.lastFrame ? `尾帧: ${mBag.lastFrame.name}` : '尾帧图 (可选)'"
              @picked="onPickLastFrame"
            />
            <span v-if="mBag.lastFrame" class="chip-preview">
              <img v-if="mBag.lastFrame.previewUrl" :src="mBag.lastFrame.previewUrl" alt="" class="chip-thumb" />
              <button type="button" class="clear-tag" @click="mBag.lastFrame = null">移除</button>
            </span>
          </div>
        </div>

        <div v-else class="attach-strip">
          <MediaPicker
            multiple
            :accept-mime="{ 'image/*': ['.png', '.jpg', '.jpeg', '.webp'] }"
            :label="`添加参考图 (${mBag.referenceImages.length}/10)`"
            @picked="onPickRefs"
          />
          <div
            v-for="(refItem, idx) in mBag.referenceImages"
            :key="refItem.id"
            class="ref-pill"
          >
            <img v-if="refItem.previewUrl" :src="refItem.previewUrl" alt="" class="chip-thumb" />
            <span class="ref-tag">&lt;ref_image_{{ idx }}&gt;</span>
            <span class="ref-name">{{ refItem.name }}</span>
            <button type="button" class="ref-del" @click="removeRef(refItem.id)">移除</button>
          </div>
        </div>

        <div class="prompt-row">
          <textarea
            v-model="form.prompt as string"
            class="prompt-input"
            rows="2"
            :placeholder="
              modelId === 'minimax_h3'
                ? '输入画面动作、运镜与环境音效描述（Ctrl + Enter 提交）...'
                : '输入画面描述或多图融合指令，如将 <ref_image_0> 主体置于雨夜街头...'
            "
            @keydown.ctrl.enter.prevent="handlePrimaryAction"
          ></textarea>

          <button
            type="button"
            class="primary-exec-btn"
            :class="{
              'is-stop': isRunning,
              'is-unready': !isRunning && !modelStatus?.in_vram,
            }"
            data-testid="primary-run-btn"
            @click="handlePrimaryAction"
          >
            {{ ws.getRunButtonLabel(modelId, Boolean(modelStatus?.in_vram)) }}
          </button>
        </div>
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
  background: var(--bg-page);
}

.result-viewport {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg-page);
  overflow: hidden;
}

.media-canvas-wrap {
  max-width: 880px;
  width: 100%;
  margin: 0 auto;
  padding: 20px 28px 12px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  height: 100%;
  min-height: 0;
}

.media-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-shrink: 0;
}

.meta-pills,
.toolbar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.info-chip {
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  font-size: 12.5px;
  color: var(--text-secondary);
}

.ephemeral-tip {
  font-size: 12px;
  color: var(--warn);
  font-weight: 500;
}

.media-frame {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  overflow: hidden;
}

.fitted-media {
  max-width: 100%;
  max-height: 100%;
  width: auto;
  height: auto;
  object-fit: contain;
  border-radius: var(--radius-md);
  box-shadow: 0 6px 20px rgba(15, 23, 42, 0.1);
}

.thumb-strip {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  flex-shrink: 0;
}

.thumb-item {
  height: 30px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  transition: background-color 0.14s ease, color 0.14s ease, border-color 0.14s ease;
}

.thumb-item:hover {
  background: var(--bg-panel);
}

.thumb-item.active {
  background: var(--primary-soft);
  border-color: transparent;
  color: var(--accent-on-soft);
}

.state-box,
.empty-stage {
  margin: auto;
  max-width: 660px;
  padding: 28px 24px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
}

.empty-logo-ring {
  width: 66px;
  height: 66px;
  border-radius: 20px;
  background: var(--bg-panel);
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.empty-logo {
  width: 36px;
  height: 36px;
  object-fit: contain;
}

.empty-title {
  margin: 0;
  font-size: 26px;
  font-weight: 500;
  letter-spacing: -0.02em;
  background: var(--gemini-grad);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.empty-desc {
  margin: 0;
  font-size: 14px;
  color: var(--text-muted);
  max-width: 500px;
}

.starter-chips {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
}

.starter-btn {
  padding: 9px 16px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease, transform 0.12s ease;
}

.starter-btn:hover {
  background: var(--primary-soft-bg);
  border-color: #c2d7f8;
  color: var(--accent-on-soft);
  transform: translateY(-1px);
}

.state-title {
  font-size: 15px;
  font-weight: 500;
  color: var(--text-main);
}

.inline-prog-track {
  width: 240px;
  height: 5px;
  border-radius: 999px;
  background: var(--bg-panel);
  overflow: hidden;
}

.inline-prog-fill {
  height: 100%;
  background: var(--primary);
  transition: width 0.25s ease;
}

.state-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  color: var(--text-muted);
}

.timer-mono {
  font-family: var(--font-mono);
  font-size: 14px;
  font-weight: 600;
  color: var(--text-main);
}

.text-link {
  color: var(--primary);
  font-weight: 500;
  text-decoration: underline;
}

.err-msg {
  margin: 0;
  padding: 12px 16px;
  border-radius: var(--radius-md);
  background: var(--danger-bg);
  font-size: 13.5px;
  color: var(--danger);
  max-width: 560px;
}

/* Gemini 底部悬浮大圆角创作坞 */
.composer-dock {
  flex-shrink: 0;
  padding: 10px 28px 20px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0) 0%, #ffffff 28%);
}

.composer-card {
  max-width: 860px;
  width: 100%;
  margin: 0 auto;
  background: var(--bg-panel);
  border-radius: var(--radius-xl);
  padding: 14px 18px 13px;
  box-shadow: var(--shadow-float);
  display: flex;
  flex-direction: column;
  gap: 10px;
  transition: background-color 0.16s ease, box-shadow 0.16s ease;
}

.composer-card:focus-within {
  background: var(--bg-page);
  box-shadow: var(--shadow-focus);
}

.attach-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.frame-slot,
.chip-preview {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.chip-thumb {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  object-fit: cover;
  border: 1px solid var(--border-soft);
}

.clear-tag,
.ref-del {
  height: 24px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
  color: var(--text-muted);
  font-size: 11.5px;
  font-weight: 500;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.clear-tag:hover,
.ref-del:hover {
  background: var(--danger-bg);
  color: var(--danger);
}

.ref-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 32px;
  padding: 0 8px 0 6px;
  border-radius: 14px;
  background: var(--bg-page);
  border: 1px solid var(--border-strong);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
  font-size: 12px;
}

.ref-tag {
  font-family: var(--font-mono);
  font-weight: 600;
  color: var(--primary);
}

.ref-name {
  max-width: 115px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-main);
}

.prompt-row {
  display: flex;
  align-items: flex-end;
  gap: 12px;
}

/* 限高 max-height: 132px 内部滚动，透明融入悬浮创作卡 */
.prompt-input {
  flex: 1;
  min-width: 0;
  min-height: 52px;
  max-height: 132px;
  overflow-y: auto;
  resize: none;
  border: none;
  outline: none;
  padding: 4px 2px;
  font-size: 15px;
  line-height: 1.6;
  color: var(--text-main);
  background: transparent;
}

.prompt-input::placeholder {
  color: #80868b;
}

@media (max-width: 760px) {
  .media-canvas-wrap {
    padding: 14px 16px 10px;
  }

  .composer-dock {
    padding: 8px 14px 14px;
  }
}

@media (max-width: 560px) {
  .prompt-row {
    flex-wrap: wrap;
  }

  .prompt-input {
    flex-basis: 100%;
  }

  .prompt-row .primary-exec-btn {
    margin-left: auto;
  }
}
</style>
