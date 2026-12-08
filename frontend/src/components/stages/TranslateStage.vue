<script setup lang="ts">
import { computed, ref } from 'vue'
import { MODEL_SPECS } from '@/specs/models'
import { useConnectionStore } from '@/stores/connection'
import { useResourcesStore } from '@/stores/resources'
import { useWorkspaceStore } from '@/stores/workspace'

const conn = useConnectionStore()
const resStore = useResourcesStore()
const ws = useWorkspaceStore()
const copied = ref(false)

const spec = MODEL_SPECS.hy_mt3
const form = computed(() => ws.forms.hy_mt3)
const task = computed(() => ws.currentTasks.hy_mt3)
const modelStatus = computed(() => resStore.getModelStatus('hy_mt3'))
const isRunning = computed(() => ws.isModelTaskActive('hy_mt3'))

const outputText = computed(() => {
  const res = task.value?.result
  if (!res) return ''
  if (typeof res.translated_text === 'string' && res.translated_text) {
    return res.translated_text
  }
  if (Array.isArray(res.translations)) {
    return (res.translations as string[]).join('\n')
  }
  return ''
})

async function copyTranslation(): Promise<void> {
  if (!outputText.value) return
  await navigator.clipboard.writeText(outputText.value)
  copied.value = true
  window.setTimeout(() => (copied.value = false), 1500)
}

function downloadTranslation(): void {
  if (!outputText.value) return
  const ext = form.value.format_type === 'srt' ? 'srt' : form.value.format_type === 'json' ? 'json' : 'txt'
  const blob = new Blob([outputText.value], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `hy_mt3_translation.${ext}`
  a.click()
  URL.revokeObjectURL(url)
}

function handleAction(): void {
  if (isRunning.value) {
    void ws.stopActiveTask('hy_mt3')
    return
  }
  if (!modelStatus.value?.in_vram) {
    conn.notify('请先通过顶栏胶囊将 Hy-MT3-7B 入驻内存并加载至显存', 'warn')
    return
  }
  void ws.runModel('hy_mt3')
}
</script>

<template>
  <div class="translate-stage">
    <!-- 上部：双栏等高对照视口（各自内部滚动，外框严格锁定高度） -->
    <div class="dual-panes">
      <!-- 左栏：待译原文 -->
      <div class="pane-card">
        <div class="pane-header">
          <span class="pane-title">
            待译源文本 ({{ form.source_lang || '自动检测语种' }})
          </span>
          <div class="pane-tools">
            <button
              v-for="st in spec.starters"
              :key="st.title"
              type="button"
              class="mini-chip"
              @click="
                form.text = st.text;
                if (st.title.includes('SRT')) form.format_type = 'srt'
              "
            >
              {{ st.title }}
            </button>
            <button
              v-if="form.text"
              type="button"
              class="mini-chip muted"
              @click="form.text = ''"
            >
              清空
            </button>
          </div>
        </div>
        <textarea
          v-model="form.text as string"
          class="pane-editor"
          placeholder="在此输入或粘贴待译文本、SRT 字幕、JSON 或 Markdown（支持 Ctrl + Enter 开始翻译）..."
          @keydown.ctrl.enter.prevent="handleAction"
        ></textarea>
      </div>

      <!-- 右栏：持久落库译文输出 -->
      <div class="pane-card output-card">
        <div class="pane-header">
          <span class="pane-title">目标译文 ({{ form.target_lang }})</span>
          <div class="pane-tools">
            <template v-if="outputText">
              <button type="button" class="mini-chip" @click="copyTranslation">
                {{ copied ? '已复制' : '复制译文' }}
              </button>
              <button type="button" class="mini-chip" @click="downloadTranslation">
                导出文件
              </button>
            </template>
            <button
              v-if="task && task.task_id !== 'sync_local'"
              type="button"
              class="mini-chip"
              @click="ws.openTaskDetail(task.task_id)"
            >
              任务详情
            </button>
          </div>
        </div>

        <div class="pane-output-scroll">
          <div v-if="isRunning" class="running-box">
            <span>正在执行多语精翻...</span>
            <span v-if="task?.progress?.stage" class="muted-note">{{ task.progress.stage }}</span>
          </div>
          <pre v-else-if="outputText" class="translated-pre">{{ outputText }}</pre>
          <div v-else-if="task?.status === 'failed'" class="err-box">
            {{ task.error?.message || '翻译任务失败' }}
          </div>
          <div v-else class="placeholder-box">
            {{ spec.emptyHint }}
          </div>
        </div>
      </div>
    </div>

    <!-- 下部：固定操作坞 -->
    <div class="translate-dock">
      <div class="dock-summary">
        <span class="summary-chip">结构模式：{{ form.format_type }}</span>
        <span class="summary-chip">
          {{ form.batch_mode ? '按行批量数组 (texts[])' : '单条全文模式 (text)' }}
        </span>
        <span class="summary-chip">字符数：{{ String(form.text || '').length }}</span>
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
.translate-stage {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  gap: 12px;
  padding: 14px 16px;
}

.dual-panes {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

@media (max-width: 860px) {
  .dual-panes {
    grid-template-columns: 1fr;
    grid-template-rows: 1fr 1fr;
  }
}

.pane-card {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}

.pane-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border-light);
  background: var(--bg-subtle);
  flex-shrink: 0;
}

.pane-title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-main);
}

.pane-tools {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.mini-chip {
  height: 24px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  border: 1px solid #c5d6f5;
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 11.5px;
  font-weight: 600;
}

.mini-chip.muted {
  border-color: var(--border-light);
  background: var(--bg-surface);
  color: var(--text-muted);
}

.pane-editor {
  flex: 1;
  min-height: 0;
  width: 100%;
  border: none;
  padding: 14px;
  resize: none;
  font-size: 13.5px;
  line-height: 1.65;
  overflow-y: auto;
}

.pane-editor:focus {
  outline: none;
}

.pane-output-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px;
  background: #fafcff;
}

.translated-pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-sans);
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--text-main);
}

.placeholder-box,
.running-box {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
  color: var(--text-muted);
  font-size: 13px;
}

.err-box {
  color: var(--danger);
  font-size: 13px;
}

.translate-dock {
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

.dock-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.summary-chip {
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  font-size: 12px;
  color: var(--text-secondary);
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
