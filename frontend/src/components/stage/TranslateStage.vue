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

const formatLabel = computed(() => {
  const ctrl = spec.primaryControls.find((c) => c.key === 'format_type')
  const fmt = String(form.value.format_type || 'plain')
  if (fmt === 'plain') return ''
  return ctrl?.options?.find((o) => o.value === fmt)?.label || fmt
})

const sourceStat = computed(() => {
  const txt = String(form.value.text || '')
  if (form.value.batch_mode) {
    return `${txt ? txt.split('\n').length : 0} 行`
  }
  return `${txt.length} 字`
})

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

function applyStarter(title: string, text: string): void {
  form.value.text = text
  if (title.includes('SRT')) form.value.format_type = 'srt'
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
  <!-- 老版 Google 翻译式布局：顶部语种栏 + 左原文 / 右译文双栏 -->
  <div class="stage-shell">
    <div class="translate-shell">
      <div class="translate-bar">
        <div class="lang-pair">
          <select v-model="form.source_lang" class="m3-select lang-sel" aria-label="源语言">
            <option value="">自动检测源语言</option>
            <option v-for="[val, label] in HY_MT3_LANGS" :key="val" :value="val">
              {{ label }}
            </option>
          </select>

          <button
            type="button"
            class="swap-btn"
            title="互换源语言与目标语言"
            @click="swapLanguages"
          >
            互换
          </button>

          <select v-model="form.target_lang" class="m3-select lang-sel" aria-label="目标语言">
            <option v-for="[val, label] in HY_MT3_LANGS" :key="val" :value="val">
              {{ label }}
            </option>
          </select>
        </div>

        <div class="mode-seg">
          <button
            type="button"
            class="seg-btn"
            :class="{ active: !form.batch_mode }"
            @click="form.batch_mode = false"
          >
            单条文本
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ active: Boolean(form.batch_mode) }"
            @click="form.batch_mode = true"
          >
            批量逐行
          </button>
        </div>
      </div>

      <div class="translate-grid">
        <!-- 左：原文输入面板 -->
        <section class="translate-pane source" data-testid="composer-dock">
          <div class="pane-head">
            <div class="pane-title-row">
              <span class="pane-title">{{ form.batch_mode ? '批量原文（每行一条）' : '原文' }}</span>
              <span v-if="formatLabel" class="lock-badge">{{ formatLabel }} 锁定</span>
            </div>
            <button
              v-if="form.text"
              type="button"
              class="ghost-btn"
              @click="form.text = ''"
            >
              清空
            </button>
          </div>

          <textarea
            v-model="form.text as string"
            class="pane-textarea"
            :placeholder="
              form.batch_mode
                ? '每行一条字幕或段落，空行原样保留（Ctrl + Enter 翻译）'
                : '输入或粘贴待翻译内容（Ctrl + Enter 翻译）'
            "
            @keydown.ctrl.enter.prevent="handleAction"
          ></textarea>

          <div class="pane-foot">
            <div class="foot-left">
              <span class="char-count">{{ sourceStat }}</span>
              <template v-if="!form.text">
                <button
                  v-for="st in spec.starters"
                  :key="st.title"
                  type="button"
                  class="starter-chip"
                  @click="applyStarter(st.title, st.text)"
                >
                  {{ st.title }}
                </button>
              </template>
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
              {{ ws.getRunButtonLabel('hy_mt3', Boolean(modelStatus?.in_vram)) }}
            </button>
          </div>
        </section>

        <!-- 右：译文输出面板 -->
        <section class="translate-pane target" data-testid="result-viewport">
          <div class="pane-head">
            <div class="pane-title-row">
              <span class="pane-title">译文</span>
              <span v-if="task?.status === 'succeeded'" class="status-badge succeeded">
                已完成 · {{ task.elapsed_sec ?? 0 }}s
              </span>
              <span v-else-if="isRunning" class="status-badge running">翻译中</span>
            </div>
            <div class="head-tools">
              <template v-if="outputText">
                <button type="button" class="ghost-btn" @click="copyTranslation">
                  {{ copied ? '已复制' : '复制' }}
                </button>
                <button type="button" class="ghost-btn" @click="downloadTranslation">
                  导出
                </button>
              </template>
              <button
                v-if="task && task.task_id !== 'sync_local' && !isRunning"
                type="button"
                class="ghost-btn"
                @click="ws.openTaskDetail(task.task_id)"
              >
                详情
              </button>
            </div>
          </div>

          <div class="pane-body">
            <div v-if="isRunning" class="pane-center">
              <div class="gemini-loader-bar"></div>
              <div class="state-title">{{ task?.progress?.stage || '正在翻译...' }}</div>
            </div>

            <MarkdownJsonBlock
              v-else-if="structuredJsonOutput !== null"
              :value="structuredJsonOutput"
              lang="json"
              :max-height="460"
            />

            <div v-else-if="translationsList.length > 1" class="batch-items">
              <div v-for="(line, idx) in translationsList" :key="idx" class="batch-row">
                <span class="batch-idx">{{ idx + 1 }}</span>
                <span class="batch-txt">{{ line || '（空行）' }}</span>
              </div>
            </div>

            <pre v-else-if="outputText" class="translated-pre">{{ outputText }}</pre>

            <div v-else-if="task && (task.status === 'failed' || task.status === 'cancelled')" class="pane-center">
              <span class="status-badge" :class="task.status">
                {{ task.status === 'cancelled' ? '任务已手动停止' : '翻译失败' }}
              </span>
              <p v-if="task.error?.message" class="err-msg">{{ task.error?.message }}</p>
            </div>

            <div v-else class="pane-center empty">
              <img :src="spec.logo" :alt="spec.shortName" class="empty-logo" />
              <p class="empty-desc">在左侧输入待译内容并点击翻译</p>
            </div>
          </div>
        </section>
      </div>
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
  padding: 22px 28px 24px;
}

.translate-shell {
  max-width: 1080px;
  min-height: 100%;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

/* 顶部语种栏：#f0f4f9 雾蓝灰大圆角条 */
.translate-bar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-radius: var(--radius-lg);
  background: var(--bg-panel);
}

.lang-pair {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 0;
  flex-wrap: wrap;
}

.lang-sel {
  width: auto;
  flex: 1 1 160px;
  min-width: 0;
  max-width: 240px;
  height: 36px;
  padding: 0 32px 0 14px;
  border-radius: var(--radius-pill);
  font-size: 13px;
  font-weight: 500;
}

.swap-btn {
  height: 34px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  background: var(--bg-page);
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.swap-btn:hover {
  background: var(--primary-soft-bg);
  color: var(--primary);
}

.mode-seg {
  display: inline-flex;
  gap: 2px;
  padding: 3px;
  border-radius: var(--radius-pill);
  background: rgba(255, 255, 255, 0.6);
  flex-shrink: 0;
}

.seg-btn {
  height: 30px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  font-size: 13px;
  font-weight: 500;
  color: var(--text-secondary);
  white-space: nowrap;
  transition: background-color 0.14s ease, color 0.14s ease, box-shadow 0.14s ease;
}

.seg-btn.active {
  background: var(--bg-page);
  color: var(--primary);
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

/* 左右双栏（窄容器自动上下堆叠） */
.translate-grid {
  flex: 1;
  min-height: 380px;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 16px;
  align-items: stretch;
}

.translate-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 340px;
  border-radius: var(--radius-lg);
  overflow: hidden;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.translate-pane.source {
  background: var(--bg-page);
  border: 1px solid var(--border-strong);
}

.translate-pane.source:focus-within {
  border-color: var(--primary);
  box-shadow: var(--shadow-focus);
}

.translate-pane.target {
  background: var(--bg-subtle);
  border: 1px solid var(--border-soft);
}

.pane-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 46px;
  padding: 8px 16px;
  border-bottom: 1px solid var(--border-soft);
}

.pane-title-row,
.head-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.pane-title {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text-main);
  white-space: nowrap;
}

.lock-badge {
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
}

.ghost-btn {
  height: 28px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
  white-space: nowrap;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.ghost-btn:hover {
  background: var(--bg-panel);
  color: var(--primary);
}

.pane-textarea {
  flex: 1;
  width: 100%;
  min-height: 200px;
  border: none;
  outline: none;
  resize: none;
  background: transparent;
  padding: 16px 18px;
  font-size: 15px;
  line-height: 1.7;
  color: var(--text-main);
}

.pane-textarea::placeholder {
  color: #80868b;
}

.pane-foot {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px 12px 16px;
  border-top: 1px solid var(--border-soft);
}

.foot-left {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex-wrap: wrap;
}

.char-count {
  font-variant-numeric: tabular-nums;
  font-size: 12.5px;
  color: var(--text-muted);
  margin-right: 4px;
  white-space: nowrap;
}

.starter-chip {
  height: 28px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
  transition: background-color 0.14s ease, color 0.14s ease, border-color 0.14s ease;
}

.starter-chip:hover {
  background: var(--primary-soft-bg);
  border-color: #c2d7f8;
  color: var(--accent-on-soft);
}

.pane-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px 18px;
}

.pane-center {
  height: 100%;
  min-height: 200px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  text-align: center;
}

.empty-logo {
  width: 34px;
  height: 34px;
  object-fit: contain;
  opacity: 0.75;
}

.empty-desc {
  margin: 0;
  font-size: 13.5px;
  color: var(--text-muted);
}

.state-title {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-main);
}

.translated-pre {
  margin: 0;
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
  gap: 8px;
}

.batch-row {
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: var(--bg-page);
  border: 1px solid var(--border-soft);
}

.batch-idx {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  color: var(--primary);
  flex-shrink: 0;
}

.batch-txt {
  font-size: 14.5px;
  line-height: 1.65;
  color: var(--text-main);
}

.err-msg {
  margin: 0;
  padding: 12px 16px;
  border-radius: var(--radius-md);
  background: var(--danger-bg);
  font-size: 13.5px;
  color: var(--danger);
  max-width: 100%;
  word-break: break-word;
}

@media (max-width: 760px) {
  .stage-shell {
    padding: 14px 12px 18px;
  }

  .translate-bar {
    padding: 8px 10px;
  }

  .pane-foot {
    flex-wrap: wrap;
  }

  .pane-foot .primary-exec-btn {
    margin-left: auto;
  }
}
</style>
