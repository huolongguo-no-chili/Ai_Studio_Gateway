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
    <!-- 1. 上方结果视窗 ResultViewport (flex: 1, min-height: 0, object-fit: contain 一屏看全) -->
    <div class="result-viewport" data-testid="result-viewport">
      <!-- 运行 / 排队态 -->
      <div v-if="task && (task.status === 'queued' || task.status === 'running')" class="state-box">
        <div class="pulse-ring"></div>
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
          <span>已耗时 {{ task.elapsed_sec ?? 0 }}s</span>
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
            <span v-if="task.media_available !== false" class="ephemeral-tip">
              临时媒体不入库，请及时下载保存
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
                及时下载视频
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
                  及时下载原图
                </a>
              </template>
            </template>
            <button
              v-if="task.task_id !== 'sync_local'"
              type="button"
              class="btn-pill"
              @click="ws.openTaskDetail(task.task_id)"
            >
              任务详情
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

      <!-- 空态：精选灵感示例 -->
      <div v-else class="empty-stage">
        <img :src="spec.logo" :alt="spec.shortName" class="empty-logo" />
        <h3 class="empty-title">{{ spec.shortName }} · {{ spec.tag }}</h3>
        <p class="empty-desc">{{ spec.emptyHint }}</p>
        <div v-if="spec.starters.length" class="starter-chips">
          <button
            v-for="st in spec.starters"
            :key="st.title"
            type="button"
            class="starter-btn"
            @click="form.prompt = st.text"
          >
            灵感示例：{{ st.title }}
          </button>
        </div>
      </div>
    </div>

    <!-- 2. 下方固定吸底输入坞 ComposerDock (永远钉在底部同一位置) -->
    <div class="composer-dock" data-testid="composer-dock">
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

.media-canvas-wrap {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

.media-toolbar {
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

.meta-pills,
.toolbar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.info-chip {
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  background: #e9eef7;
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--text-secondary);
}

.ephemeral-tip {
  font-size: 11.5px;
  color: var(--warn);
  font-weight: 600;
}

.media-frame {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  background: #f5f8fd;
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
  padding: 8px 12px;
  border-top: 1px solid var(--border-light);
  background: var(--bg-surface);
  flex-shrink: 0;
}

.thumb-item {
  height: 26px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  font-size: 12px;
  font-weight: 600;
}

.thumb-item.active {
  background: var(--primary);
  border-color: var(--primary);
  color: #ffffff;
}

.state-box,
.empty-stage {
  margin: auto;
  max-width: 560px;
  padding: 24px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.empty-logo {
  width: 44px;
  height: 44px;
  object-fit: contain;
}

.empty-title {
  margin: 4px 0 0;
  font-size: 16px;
  font-weight: 700;
}

.empty-desc {
  margin: 0;
  font-size: 13px;
  color: var(--text-muted);
}

.starter-chips {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
}

.starter-btn {
  height: 30px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  border: 1px solid #c5d6f5;
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 12px;
  font-weight: 600;
}

.starter-btn:hover {
  background: var(--primary-soft);
}

.pulse-ring {
  width: 34px;
  height: 34px;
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

.state-title {
  font-size: 14px;
  font-weight: 700;
}

.inline-prog-track {
  width: 240px;
  height: 6px;
  border-radius: 999px;
  background: var(--bg-tint);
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
  gap: 8px;
  font-size: 12px;
  color: var(--text-muted);
}

.text-link {
  color: var(--primary);
  font-weight: 600;
  text-decoration: underline;
}

.err-msg {
  margin: 0;
  font-size: 13px;
  color: var(--danger);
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
  width: 22px;
  height: 22px;
  border-radius: 5px;
  object-fit: cover;
  border: 1px solid var(--border-light);
}

.clear-tag,
.ref-del {
  height: 24px;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  background: var(--danger-bg);
  color: var(--danger);
  font-size: 11px;
  font-weight: 600;
}

.ref-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  font-size: 11.5px;
}

.ref-tag {
  font-family: var(--font-mono);
  font-weight: 700;
  color: var(--primary);
}

.ref-name {
  max-width: 110px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.prompt-row {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}

/* 方案 3.1：限高 max-height: 132px 内部滚动，禁拖拽撑爆页面 */
.prompt-input {
  flex: 1;
  min-width: 0;
  min-height: 54px;
  max-height: 132px;
  overflow-y: auto;
  resize: none;
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  padding: 8px 11px;
  font-size: 13px;
  line-height: 1.45;
  background: var(--bg-subtle);
}

.prompt-input:focus {
  outline: none;
  background: var(--bg-surface);
  border-color: var(--primary);
}
</style>
