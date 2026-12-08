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

export function bootstrapAuthFromUrl(): string | null {
  if (typeof window === 'undefined') return null
  let extracted: string | null = null

  if (window.location.hash && window.location.hash.includes('api_key=')) {
    const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ''))
    const k = hashParams.get('api_key')?.trim()
    if (k) {
      extracted = k
      hashParams.delete('api_key')
      const rest = hashParams.toString()
      window.history.replaceState(
        null,
        '',
        window.location.pathname + window.location.search + (rest ? `#${rest}` : ''),
      )
    }
  }

  const searchParams = new URLSearchParams(window.location.search)
  const qKey = searchParams.get('api_key')?.trim()
  if (qKey) {
    extracted = qKey
    searchParams.delete('api_key')
    const rest = searchParams.toString()
    window.history.replaceState(
      null,
      '',
      window.location.pathname + (rest ? `?${rest}` : '') + window.location.hash,
    )
  }

  if (extracted) {
    window.localStorage.setItem(STORAGE_KEY_API_KEY, extracted)
  }
  return extracted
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

export function getStoredBaseUrl(): string {
  if (typeof window === 'undefined') return ''
  return (window.localStorage.getItem(STORAGE_KEY_BASE_URL) || '').replace(/\/+$/, '')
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
  const base = getStoredBaseUrl()
  const url = path.startsWith('http') ? path : `${base}${path}`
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
