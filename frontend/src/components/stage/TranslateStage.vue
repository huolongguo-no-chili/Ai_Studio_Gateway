<script setup lang="ts">
import { computed, ref } from 'vue'
import MarkdownJsonBlock from '@/components/common/MarkdownJsonBlock.vue'
import { HY_MT3_LANGS, MODEL_SPECS } from '@/specs/models'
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

const translationsList = computed<string[]>(() => {
  const res = task.value?.result
  if (!res) return []
  if (Array.isArray(res.translations) && res.translations.length > 1) {
    return res.translations as string[]
  }
  if (typeof res.translated_text === 'string' && res.translated_text) {
    return [res.translated_text]
  }
  if (Array.isArray(res.translations) && res.translations.length === 1) {
    return [String(res.translations[0])]
  }
  return []
})

const outputText = computed(() => translationsList.value.join('\n'))

const structuredJsonOutput = computed<unknown | null>(() => {
  const raw = outputText.value.trim()
  if (!raw) return null
  const taskFmt = task.value?.request_details?.format_type || form.value.format_type
  const looksJson =
    (raw.startsWith('{') && raw.endsWith('}')) || (raw.startsWith('[') && raw.endsWith(']'))
  if (taskFmt !== 'json' && !looksJson) return null
  try {
    const parsed = JSON.parse(raw)
    if (parsed && typeof parsed === 'object') return parsed
  } catch {
    // 若选择了 json 模式但译文非严格 JSON，仍走 MarkdownJsonBlock 原文代码块渲染
    if (taskFmt === 'json') return raw
  }
  return null
})

function swapLanguages(): void {
  if (!form.value.source_lang) {
    form.value.source_lang = form.value.target_lang || 'English'
    form.value.target_lang = form.value.source_lang === 'Chinese' ? 'English' : 'Chinese'
    return
  }
  const prevSrc = form.value.source_lang
  form.value.source_lang = form.value.target_lang
  form.value.target_lang = prevSrc
}

async function copyTranslation(): Promise<void> {
  if (!outputText.value) return
  await navigator.clipboard.writeText(outputText.value)
  copied.value = true
  window.setTimeout(() => (copied.value = false), 1500)
}

function downloadTranslation(): void {
  if (!outputText.value) return
  const fmt = String(form.value.format_type || 'plain')
  const ext = fmt === 'srt' ? 'srt' : fmt === 'json' ? 'json' : fmt === 'markdown' ? 'md' : fmt === 'html' ? 'html' : 'txt'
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
  <div class="stage-shell">
    <!-- 1. 上方结果视窗 ResultViewport：专注呈现结构化译文、复制与导出（与生图/音频 100% 同一三区骨架） -->
    <div class="result-viewport" data-testid="result-viewport">
      <div class="viewport-header">
        <div class="header-badges">
          <span class="lang-dir-pill">
            {{ form.source_lang || '自动检测' }} 至 {{ form.target_lang }}
          </span>
          <span class="fmt-pill">结构锁定: {{ form.format_type }}</span>
          <span v-if="task?.status === 'succeeded'" class="status-badge succeeded">
            已落库 · {{ task.elapsed_sec ?? 0 }}s
          </span>
        </div>

        <div class="header-tools">
          <template v-if="outputText">
            <button type="button" class="btn-pill" @click="copyTranslation">
              {{ copied ? '已复制' : '复制译文' }}
            </button>
            <button type="button" class="btn-pill primary" @click="downloadTranslation">
              导出译文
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

      <div class="viewport-scroll">
        <div v-if="isRunning" class="center-state">
          <div class="pulse-ring"></div>
          <div class="state-title">{{ task?.progress?.stage || '正在执行多语结构化精翻...' }}</div>
        </div>

        <MarkdownJsonBlock
          v-else-if="structuredJsonOutput !== null"
          :value="structuredJsonOutput"
          lang="json"
          :max-height="460"
        />

        <template v-else-if="translationsList.length > 1">
          <div class="batch-items">
            <div v-for="(line, idx) in translationsList" :key="idx" class="batch-row">
              <span class="batch-idx">#{{ idx + 1 }}</span>
              <span class="batch-txt">{{ line || '（空行原样保留）' }}</span>
            </div>
          </div>
        </template>

        <pre v-else-if="outputText" class="translated-pre">{{ outputText }}</pre>

        <div v-else-if="task && (task.status === 'failed' || task.status === 'cancelled')" class="center-state">
          <span class="status-badge" :class="task.status">
            {{ task.status === 'cancelled' ? '任务已手动停止' : '翻译执行失败' }}
          </span>
          <p class="err-msg">{{ task.error?.message }}</p>
        </div>

        <div v-else class="center-state">
          <img :src="spec.logo" :alt="spec.shortName" class="empty-logo" />
          <h3 class="empty-title">{{ spec.shortName }} · 102 语种工业级精翻</h3>
          <p class="empty-desc">{{ spec.emptyHint }}</p>
          <div class="starter-chips">
            <button
              v-for="st in spec.starters"
              :key="st.title"
              type="button"
              class="starter-btn"
              @click="
                form.text = st.text;
                if (st.title.includes('SRT')) form.format_type = 'srt'
              "
            >
              填入示例：{{ st.title }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 2. 下方固定吸底输入坞 ComposerDock：源/目标语言快捷切换栏 + 单条/批量切换 + 限高待译原文框 + 右下角运行/停止 -->
    <div class="composer-dock" data-testid="composer-dock">
      <div class="lang-quick-bar">
        <div class="lang-selectors">
          <select v-model="form.source_lang" class="m3-select quick-sel" aria-label="源语言">
            <option value="">自动检测源语种</option>
            <option v-for="[val, label] in HY_MT3_LANGS" :key="val" :value="val">
              {{ label }}
            </option>
          </select>

          <button type="button" class="swap-pill" @click="swapLanguages">
            互换语种
          </button>

          <select v-model="form.target_lang" class="m3-select quick-sel" aria-label="目标语言">
            <option v-for="[val, label] in HY_MT3_LANGS" :key="val" :value="val">
              {{ label }}
            </option>
          </select>
        </div>

        <div class="mode-quick-tools">
          <button
            type="button"
            class="mode-toggle-pill"
            :class="{ active: Boolean(form.batch_mode) }"
            @click="form.batch_mode = !form.batch_mode"
          >
            {{ form.batch_mode ? '批量逐行模式 (texts[])' : '单条全文模式 (text)' }}
          </button>
          <span class="char-count">{{ String(form.text || '').length }} 字符</span>
          <button
            v-if="form.text"
            type="button"
            class="clear-text-btn"
            @click="form.text = ''"
          >
            清空
          </button>
        </div>
      </div>

      <div class="input-exec-row">
        <textarea
          v-model="form.text as string"
          class="source-input"
          rows="3"
          placeholder="在此输入或粘贴待译原文、SRT 字幕、JSON 或 Markdown（Ctrl + Enter 提交翻译）..."
          @keydown.ctrl.enter.prevent="handleAction"
        ></textarea>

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
          {{ ws.getRunButtonLabel('hy_mt3', Boolean(modelStatus?.in_vram)) }}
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

.viewport-header {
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

.header-badges,
.header-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.lang-dir-pill {
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 12px;
  font-weight: 700;
}

.fmt-pill {
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  background: var(--bg-tint);
  color: var(--text-secondary);
  font-size: 11.5px;
  font-weight: 600;
}

.viewport-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px 18px;
}

.translated-pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-sans);
  font-size: 14px;
  line-height: 1.7;
  color: var(--text-main);
}

.batch-items {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.batch-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
}

.batch-idx {
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 700;
  color: var(--primary);
}

.batch-txt {
  font-size: 13.5px;
  line-height: 1.55;
}

.center-state {
  height: 100%;
  max-width: 560px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  text-align: center;
}

.empty-logo {
  width: 42px;
  height: 42px;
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

.err-msg {
  margin: 0;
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

.lang-quick-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.lang-selectors,
.mode-quick-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.quick-sel {
  width: auto;
  min-width: 150px;
  height: 30px;
  padding: 0 10px;
  font-size: 12px;
  font-weight: 600;
}

.swap-pill,
.mode-toggle-pill {
  height: 30px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-light);
  background: var(--bg-subtle);
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-secondary);
}

.mode-toggle-pill.active {
  border-color: var(--primary);
  background: var(--primary-soft-bg);
  color: var(--primary);
}

.char-count {
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--text-muted);
}

.clear-text-btn {
  height: 24px;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  background: var(--danger-bg);
  color: var(--danger);
  font-size: 11px;
  font-weight: 600;
}

.input-exec-row {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}

.source-input {
  flex: 1;
  min-width: 0;
  min-height: 60px;
  max-height: 124px;
  overflow-y: auto;
  resize: none;
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  padding: 8px 11px;
  font-size: 13px;
  line-height: 1.5;
  background: var(--bg-subtle);
}

.source-input:focus {
  outline: none;
  background: var(--bg-surface);
  border-color: var(--primary);
}
</style>
