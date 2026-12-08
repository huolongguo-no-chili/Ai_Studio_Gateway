<script setup lang="ts">
import { computed, ref } from 'vue'
import { translationJsonText } from './translation'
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

const structuredJsonOutput = computed(() => translationJsonText(
  translationsList.value, task.value?.request_details?.format_type ?? form.value.format_type,
))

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
    <!-- 1. 上方结果视窗 ResultViewport（与视觉/音频 100% 统一纯白居中聚焦画布） -->
    <div class="result-viewport" data-testid="result-viewport">
      <div class="viewport-inner">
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
            <div class="empty-logo-ring">
              <img :src="spec.logo" :alt="spec.shortName" class="empty-logo" />
            </div>
            <div class="gemini-loader-bar"></div>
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
            <div class="empty-logo-ring">
              <img :src="spec.logo" :alt="spec.shortName" class="empty-logo" />
            </div>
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
                {{ st.title }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 2. 下方 Gemini 悬浮大圆角输入坞 ComposerDock -->
    <div class="composer-dock" data-testid="composer-dock">
      <div class="composer-card">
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

.viewport-inner {
  max-width: 900px;
  width: 100%;
  height: 100%;
  min-height: 0;
  margin: 0 auto;
  padding: 18px 28px 10px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.viewport-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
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
  padding: 4px 12px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 12.5px;
  font-weight: 500;
}

.fmt-pill {
  padding: 4px 11px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
}

.viewport-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.translated-pre {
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

.batch-items {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.batch-row {
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 12px 16px;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  border: 1px solid var(--border-soft);
}

.batch-idx {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  color: var(--primary);
}

.batch-txt {
  font-size: 14.5px;
  line-height: 1.65;
  color: var(--text-main);
}

.center-state {
  height: 100%;
  max-width: 640px;
  margin: 0 auto;
  padding: 20px 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  text-align: center;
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

.err-msg {
  margin: 0;
  padding: 12px 16px;
  border-radius: var(--radius-md);
  background: var(--danger-bg);
  font-size: 13.5px;
  color: var(--danger);
}

/* Gemini 底部悬浮大圆角创作坞 */
.composer-dock {
  flex-shrink: 0;
  padding: 10px 28px 20px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0) 0%, #ffffff 28%);
}

.composer-card {
  max-width: 900px;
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
  gap: 7px;
}

.quick-sel {
  width: auto;
  min-width: 150px;
  height: 32px;
  padding: 0 30px 0 12px;
  border-radius: var(--radius-pill);
  font-size: 12.5px;
  font-weight: 500;
  background-color: rgba(255, 255, 255, 0.92);
}

.swap-pill,
.mode-toggle-pill {
  height: 32px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  border: 1px solid rgba(223, 229, 238, 0.9);
  background: rgba(255, 255, 255, 0.9);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
  transition: background-color 0.14s ease, color 0.14s ease, border-color 0.14s ease;
}

.swap-pill:hover,
.mode-toggle-pill:hover {
  background: var(--primary-soft-bg);
  color: var(--primary);
  border-color: #bdd6fb;
}

.mode-toggle-pill.active {
  border-color: transparent;
  background: var(--primary-soft);
  color: var(--accent-on-soft);
}

.char-count {
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  font-size: 12px;
  color: var(--text-muted);
}

.clear-text-btn {
  height: 26px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  background: var(--bg-page);
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 500;
}

.clear-text-btn:hover {
  background: var(--danger-bg);
  color: var(--danger);
}

.input-exec-row {
  display: flex;
  align-items: flex-end;
  gap: 12px;
}

.source-input {
  flex: 1;
  min-width: 0;
  min-height: 58px;
  max-height: 124px;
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

.source-input::placeholder {
  color: #80868b;
}

@media (max-width: 760px) {
  .viewport-inner {
    padding: 14px 16px 8px;
  }

  .composer-dock {
    padding: 8px 14px 14px;
  }
}
</style>
