const STORAGE_KEY_API_KEY = 'ai_studio_gateway_api_key'
const STORAGE_KEY_BASE_URL = 'ai_studio_gateway_base_url'

export class ApiError extends Error {
  code: string
  status: number
  details?: unknown

  constructor(message: string, status: number, code = 'api_error', details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.details = details
  }
}

// Discard legacy credentials before Vue Router captures the initial location.
export function stripApiKeyFromUrl(): void {
  if (typeof window === 'undefined') return
  const url = new URL(window.location.href)
  const fragment = new URLSearchParams(url.hash.slice(1))
  const inHash = fragment.has('api_key')
  if (!url.searchParams.has('api_key') && !inHash) return
  url.searchParams.delete('api_key')
  if (inHash) {
    fragment.delete('api_key')
    url.hash = fragment.toString()
  }
  window.history.replaceState(window.history.state, '', url.href)
}

export function getStoredApiKey(): string {
  if (typeof window === 'undefined') return ''
  return window.localStorage.getItem(STORAGE_KEY_API_KEY) || ''
}

export function setStoredApiKey(key: string): void {
  if (typeof window === 'undefined') return
  const trimmed = key.trim()
  if (trimmed) {
    window.localStorage.setItem(STORAGE_KEY_API_KEY, trimmed)
  } else {
    window.localStorage.removeItem(STORAGE_KEY_API_KEY)
  }
}

export function validBaseUrl(value: string): boolean {
  if (!value.trim()) return true
  try {
    const url = new URL(value)
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password &&
      !value.includes('?') && !value.includes('#')
  } catch {
    return false
  }
}

export function getStoredBaseUrl(): string {
  if (typeof window === 'undefined') return ''
  const saved = window.localStorage.getItem(STORAGE_KEY_BASE_URL) || ''
  if (!validBaseUrl(saved)) {
    // Never silently send a remote gateway key to the current origin.
    setStoredApiKey('')
    window.localStorage.removeItem(STORAGE_KEY_BASE_URL)
    return ''
  }
  return saved.replace(/\/+$/, '')
}

export function setStoredBaseUrl(url: string): void {
  if (typeof window === 'undefined') return
  const trimmed = url.trim().replace(/\/+$/, '')
  if (trimmed) {
    window.localStorage.setItem(STORAGE_KEY_BASE_URL, trimmed)
  } else {
    window.localStorage.removeItem(STORAGE_KEY_BASE_URL)
  }
}

export function resolveOrigin(): string {
  const custom = getStoredBaseUrl()
  if (custom) return custom
  return typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8765'
}

export async function apiRequest<T>(
  path: string,
  options: {
    method?: 'GET' | 'POST' | 'DELETE'
    json?: unknown
    formData?: FormData
    signal?: AbortSignal
    headers?: Record<string, string>
  } = {},
): Promise<T> {
  if (!path.startsWith('/api/v1/')) throw new Error('无效的网关请求路径')
  const url = getStoredBaseUrl() + path
  const headers: Record<string, string> = { ...(options.headers || {}) }
  const apiKey = getStoredApiKey()
  if (apiKey) {
    headers['X-API-Key'] = apiKey
  }

  let body: BodyInit | undefined
  if (options.formData) {
    body = options.formData
  } else if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.json)
  }

  const resp = await fetch(url, {
    method: options.method || 'GET',
    headers,
    body,
    signal: options.signal,
    redirect: 'error',
  })

  const contentType = resp.headers.get('content-type') || ''
  const isJson = contentType.includes('application/json')
  const payload = isJson ? await resp.json().catch(() => null) : await resp.text().catch(() => '')

  if (!resp.ok) {
    if (payload && typeof payload === 'object' && 'error' in payload) {
      const errObj = (payload as { error: { code?: string; message?: string; details?: unknown } }).error
      throw new ApiError(
        errObj?.message || `请求失败 (HTTP ${resp.status})`,
        resp.status,
        errObj?.code || 'gateway_error',
        errObj?.details,
      )
    }
    throw new ApiError(
      typeof payload === 'string' && payload ? payload : `请求失败 (HTTP ${resp.status})`,
      resp.status,
      resp.status === 401 ? 'unauthorized' : 'http_error',
    )
  }

  return payload as T
}
