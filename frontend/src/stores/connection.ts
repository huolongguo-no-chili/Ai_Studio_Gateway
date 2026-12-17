import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  getStoredApiKey,
  getStoredBaseUrl,
  resolveOrigin,
  setStoredApiKey,
  setStoredBaseUrl,
  validBaseUrl,
} from '@/api/client'

export interface ToastItem {
  id: number
  kind: 'info' | 'ok' | 'warn' | 'err'
  text: string
}

export const useConnectionStore = defineStore('connection', () => {
  const baseUrl = ref<string>(getStoredBaseUrl())
  const apiKey = ref<string>(getStoredApiKey())
  const authError = ref<boolean>(false)
  const offlineError = ref<string>('')
  const showAuthModal = ref<boolean>(false)
  const toasts = ref<ToastItem[]>([])
  let toastSeq = 0

  if (typeof window !== 'undefined') {
    window.addEventListener('storage', (e) => {
      if (e.key === 'ai_studio_gateway_api_key' || e.key === null) {
        apiKey.value = getStoredApiKey()
      }
      if (e.key === 'ai_studio_gateway_base_url' || e.key === null) {
        baseUrl.value = getStoredBaseUrl()
      }
    })
  }

  function notify(text: string, kind: ToastItem['kind'] = 'info', durationMs = 3600): void {
    const id = ++toastSeq
    toasts.value.push({ id, kind, text })
    if (toasts.value.length > 4) {
      toasts.value.shift()
    }
    window.setTimeout(() => {
      toasts.value = toasts.value.filter((t) => t.id !== id)
    }, durationMs)
  }

  function saveConnection(newKey: string, newBaseUrl: string): boolean {
    if (!validBaseUrl(newBaseUrl)) {
      notify('请填写不含账号、密码、查询参数和片段的 HTTP(S) 网关地址，或留空使用同源地址', 'err')
      return false
    }
    setStoredApiKey(newKey)
    setStoredBaseUrl(newBaseUrl)
    apiKey.value = getStoredApiKey()
    baseUrl.value = getStoredBaseUrl()
    authError.value = false
    offlineError.value = ''
    showAuthModal.value = false
    notify('网关连接凭证已保存', 'ok')
    return true
  }

  function markUnauthorized(): void {
    authError.value = true
  }

  function markConnected(): void {
    authError.value = false
    offlineError.value = ''
  }

  function currentOrigin(): string {
    return resolveOrigin()
  }

  return {
    apiKey,
    baseUrl,
    authError,
    offlineError,
    showAuthModal,
    toasts,
    notify,
    saveConnection,
    markUnauthorized,
    markConnected,
    currentOrigin,
  }
})
