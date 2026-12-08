<script setup lang="ts">
import { computed, ref } from 'vue'

const props = withDefaults(
  defineProps<{
    value: unknown
    lang?: 'json' | 'bash' | 'python' | 'typescript' | 'text'
    maxHeight?: number
  }>(),
  {
    lang: 'json',
    maxHeight: 340,
  },
)

const copied = ref(false)

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

const rawText = computed(() => {
  if (typeof props.value === 'string') {
    return props.value
  }
  try {
    return JSON.stringify(props.value ?? {}, null, 2)
  } catch {
    return String(props.value ?? '')
  }
})

/**
 * 严格先对每个 Token 执行 HTML 转义防止 XSS，再包裹语法高亮标签。
 */
const highlightedHtml = computed(() => {
  const src = rawText.value
  if (props.lang !== 'json') {
    return escapeHtml(src)
  }
  const tokenRe =
    /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g
  let result = ''
  let lastIndex = 0
  let match: RegExpExecArray | null
  while ((match = tokenRe.exec(src)) !== null) {
    if (match.index > lastIndex) {
      result += escapeHtml(src.slice(lastIndex, match.index))
    }
    const token = match[0]
    const safeToken = escapeHtml(token)
    let cls = 'tok-num'
    if (token.startsWith('"')) {
      cls = token.endsWith(':') ? 'tok-key' : 'tok-str'
    } else if (token === 'true' || token === 'false') {
      cls = 'tok-bool'
    } else if (token === 'null') {
      cls = 'tok-null'
    }
    result += `<span class="${cls}">${safeToken}</span>`
    lastIndex = tokenRe.lastIndex
  }
  if (lastIndex < src.length) {
    result += escapeHtml(src.slice(lastIndex))
  }
  return result
})

async function copyCode(): Promise<void> {
  try {
    await navigator.clipboard.writeText(rawText.value)
    copied.value = true
    window.setTimeout(() => {
      copied.value = false
    }, 1600)
  } catch {
    // 剪贴板权限受限时静默跳过
  }
}
</script>

<template>
  <div class="md-code-block">
    <div class="md-code-header">
      <span class="md-code-lang">{{ lang }}</span>
      <button type="button" class="md-code-copy" @click="copyCode">
        {{ copied ? '已复制' : '复制代码' }}
      </button>
    </div>
    <!-- eslint-disable-next-line vue/no-v-html -->
    <pre class="md-code-pre" :style="{ maxHeight: `${maxHeight}px` }" v-html="highlightedHtml"></pre>
  </div>
</template>
