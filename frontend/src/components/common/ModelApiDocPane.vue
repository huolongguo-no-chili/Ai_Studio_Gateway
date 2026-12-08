<script setup lang="ts">
import { computed, ref } from 'vue'
import MarkdownJsonBlock from '@/components/common/MarkdownJsonBlock.vue'
import {
  MODEL_SPECS,
  buildInferenceSubmission,
  generateCodeSnippet,
  requestParameterRows,
} from '@/specs/models'
import { useConnectionStore } from '@/stores/connection'
import { useWorkspaceStore } from '@/stores/workspace'
import type { ModelId } from '@/types/gateway'

const props = defineProps<{
  modelId: ModelId
}>()

const conn = useConnectionStore()
const ws = useWorkspaceStore()
const codeLang = ref<'curl' | 'python' | 'typescript'>('curl')

const spec = computed(() => MODEL_SPECS[props.modelId])

const requestRows = computed(() => requestParameterRows(spec.value))

const liveSubmission = computed(() => {
  try {
    return buildInferenceSubmission(props.modelId, ws.forms[props.modelId], ws.media[props.modelId])
  } catch {
    return {
      payload: { ...ws.forms[props.modelId] },
      formData: null,
      fileHints: [],
      isAsync: true,
    }
  }
})

const snippetText = computed(() =>
  generateCodeSnippet({
    modelId: props.modelId,
    origin: conn.currentOrigin(),
    apiKey: conn.apiKey || 'YOUR_API_KEY',
    lang: codeLang.value,
    payload: liveSubmission.value.payload,
    files: liveSubmission.value.fileHints,
    isAsync: liveSubmission.value.isAsync,
  }),
)
</script>

<template>
  <div class="api-doc-scroll">
    <div class="doc-container">
      <section class="endpoint-banner">
        <div class="endpoint-bar">
          <span class="method-pill">POST</span>
          <code class="endpoint-code">{{ spec.endpoint }}</code>
          <span class="meta-tag">{{ spec.contentTypeHint }}</span>
          <span class="meta-tag">{{ spec.respModeHint }}</span>
        </div>
        <p class="doc-summary">{{ spec.summary }}</p>
      </section>

      <section class="doc-card padded">
        <div class="section-head">
          <h3>实时调用示例（与右侧参数面板实时联动）</h3>
          <div class="lang-tabs">
            <button
              type="button"
              class="lang-btn"
              :class="{ active: codeLang === 'curl' }"
              @click="codeLang = 'curl'"
            >
              cURL
            </button>
            <button
              type="button"
              class="lang-btn"
              :class="{ active: codeLang === 'python' }"
              @click="codeLang = 'python'"
            >
              Python
            </button>
            <button
              type="button"
              class="lang-btn"
              :class="{ active: codeLang === 'typescript' }"
              @click="codeLang = 'typescript'"
            >
              TypeScript
            </button>
          </div>
        </div>
        <MarkdownJsonBlock
          :value="snippetText"
          :lang="codeLang === 'curl' ? 'bash' : codeLang"
          :max-height="340"
        />
      </section>

      <section class="doc-card">
        <div class="doc-card-head">请求参数契约</div>
        <div class="table-wrap">
          <table class="doc-table">
            <thead>
              <tr>
                <th>字段名</th>
                <th>层级</th>
                <th>类型</th>
                <th>默认值</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in requestRows" :key="row[0]">
                <td><code class="code-field">{{ row[0] }}</code></td>
                <td>
                  <span class="tier-tag" :class="{ primary: row[1] === '主要' }">{{ row[1] }}</span>
                </td>
                <td><code class="code-meta">{{ row[2] }}</code></td>
                <td><code class="code-meta">{{ row[3] }}</code></td>
                <td>{{ row[4] }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section v-for="cap in spec.capabilities" :key="cap.title" class="doc-card">
        <div class="doc-card-head">{{ cap.title }}</div>
        <div v-if="cap.type === 'matrix' && cap.columns && cap.rows" class="table-wrap">
          <table class="doc-table">
            <thead>
              <tr>
                <th v-for="c in cap.columns" :key="c">{{ c }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(r, idx) in cap.rows" :key="idx">
                <td v-for="(cell, cIdx) in r" :key="cIdx">{{ cell }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else-if="cap.type === 'tags' && cap.items" class="cap-body">
          <div class="tag-cloud">
            <span v-for="t in cap.items" :key="t" class="enum-chip">{{ t }}</span>
          </div>
        </div>
        <div v-else-if="cap.type === 'notes' && cap.items" class="cap-body">
          <ul class="notes-list">
            <li v-for="n in cap.items" :key="n">{{ n }}</li>
          </ul>
        </div>
      </section>

      <section class="doc-card padded">
        <h3 class="card-sub-title">标准 JSON 响应结构示例</h3>
        <MarkdownJsonBlock :value="spec.sampleResponse" lang="json" :max-height="360" />
      </section>
    </div>
  </div>
</template>

<style scoped>
.api-doc-scroll {
  height: 100%;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 28px 36px 40px;
  background: var(--bg-page);
}

.doc-container {
  max-width: 960px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.endpoint-banner {
  padding: 16px 20px;
  border-radius: var(--radius-lg);
  background: var(--bg-panel);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.doc-card {
  background: var(--bg-page);
  border: 1px solid var(--border-soft);
  border-radius: var(--radius-lg);
  overflow: hidden;
}

.doc-card.padded {
  padding: 18px 20px;
}

.doc-card-head {
  padding: 14px 18px;
  border-bottom: 1px solid var(--border-soft);
  background: var(--bg-subtle);
  font-size: 14px;
  font-weight: 600;
  color: var(--text-main);
}

.card-sub-title {
  margin: 0 0 12px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-main);
}

.endpoint-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.method-pill {
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  background: var(--primary);
  color: #ffffff;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
}

.endpoint-code {
  font-family: var(--font-mono);
  font-size: 14px;
  font-weight: 500;
  color: var(--text-main);
  word-break: break-all;
}

.meta-tag {
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  background: var(--bg-page);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
}

.doc-summary {
  margin: 0;
  color: var(--text-secondary);
  font-size: 13.5px;
}

.section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 14px;
}

.section-head h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}

.lang-tabs {
  display: inline-flex;
  gap: 4px;
  padding: 3px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
}

.lang-btn {
  height: 28px;
  padding: 0 13px;
  border-radius: var(--radius-pill);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
  transition: background-color 0.14s ease, color 0.14s ease;
}

.lang-btn.active {
  background: var(--bg-page);
  color: var(--primary);
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.table-wrap {
  overflow-x: auto;
}

.doc-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13.5px;
}

.doc-table th,
.doc-table td {
  padding: 12px 16px;
  border-bottom: 1px solid var(--border-soft);
  text-align: left;
  vertical-align: top;
}

.doc-table th {
  background: var(--bg-subtle);
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-muted);
}

.doc-table tr:last-child td {
  border-bottom: none;
}

.code-field {
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-main);
}

.code-meta {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-secondary);
}

.tier-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
  background: var(--bg-panel);
  color: var(--text-muted);
}

.tier-tag.primary {
  background: var(--primary-soft-bg);
  color: var(--primary);
}

.cap-body {
  padding: 16px 18px;
}

.tag-cloud {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.enum-chip {
  padding: 3px 9px;
  border-radius: 8px;
  background: var(--bg-panel);
  border: 1px solid var(--border-soft);
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-secondary);
}

.notes-list {
  margin: 0;
  padding-left: 18px;
  color: var(--text-secondary);
  font-size: 13.5px;
  line-height: 1.75;
}

@media (max-width: 760px) {
  .api-doc-scroll {
    padding: 18px 16px 28px;
  }
}
</style>
