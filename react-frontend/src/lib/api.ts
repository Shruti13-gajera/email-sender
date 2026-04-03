/**
 * Calls the Flask backend under /api (blueprint). No backend changes.
 *
 * Dev: Vite proxies /api → http://127.0.0.1:5000
 * Prod: set VITE_API_BASE e.g. http://127.0.0.1:5000 (requests go to `${base}/api/...`)
 */
const API_PREFIX = '/api'

function baseUrl(): string {
  const env = import.meta.env.VITE_API_BASE?.replace(/\/$/, '') ?? ''
  return env ? `${env}${API_PREFIX}` : API_PREFIX
}

async function parseJson(res: Response): Promise<unknown> {
  const text = await res.text()
  if (!text) return {}
  try {
    return JSON.parse(text) as unknown
  } catch {
    return { message: text }
  }
}

export class ApiHttpError extends Error {
  status: number
  body: unknown
  constructor(status: number, body: unknown, message?: string) {
    super(message || `HTTP ${status}`)
    this.status = status
    this.body = body
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const url = `${baseUrl()}${path.startsWith('/') ? path : `/${path}`}`
  const res = await fetch(url, {
    ...init,
    headers: {
      ...(init.body ? { 'Content-Type': 'application/json' } : {}),
      ...init.headers,
    },
  })
  const data = (await parseJson(res)) as T
  if (!res.ok) {
    const msg =
      typeof data === 'object' && data !== null && 'message' in data
        ? String((data as { message: unknown }).message)
        : res.statusText
    throw new ApiHttpError(res.status, data, msg)
  }
  return data
}

// --- Types aligned with backend/blueprints/api.py + services ---

export interface StatusResponse {
  status: 'running' | 'idle'
  auto_recovery?: boolean
  timestamp?: string
}

/** WarmupService.get_stats() merges into state dict */
export interface StatsResponse {
  success_rate?: string
  total_messages?: number
  warmup_start_date?: string
  [key: string]: unknown
}

export interface LogEntry {
  time: string
  msg: string
}

export interface AccountRow {
  email: string
  name?: string
  company?: string
  sent_today: number
  limit_today: number
  day: number
}

export interface ReceiverRow {
  email: string
  name?: string
}

export interface ConfigResponse {
  auto_recovery?: boolean
  [key: string]: unknown
}

export interface MessageOnly {
  message: string
  success?: boolean
  pid?: number
}

export const api = {
  getStatus: () => request<StatusResponse>('/status'),
  getStats: () => request<StatsResponse>('/stats'),
  getLogs: () => request<LogEntry[]>('/logs'),
  getAccounts: () => request<AccountRow[]>('/accounts'),
  getReceivers: () => request<ReceiverRow[]>('/receivers'),

  postStart: () => request<MessageOnly>('/start', { method: 'POST' }),
  postStop: () => request<MessageOnly>('/stop', { method: 'POST' }),

  postSettings: (body: { auto_recovery?: boolean }) =>
    request<ConfigResponse>('/settings', { method: 'POST', body: JSON.stringify(body) }),

  postReceivers: (body: { email: string; name?: string }) =>
    request<MessageOnly>('/receivers', { method: 'POST', body: JSON.stringify(body) }),

  deleteReceiver: (email: string) =>
    request<MessageOnly>('/receivers', { method: 'DELETE', body: JSON.stringify({ email }) }),

  postTestConnection: (email: string) =>
    request<{ message: string; success: boolean }>('/test-connection', {
      method: 'POST',
      body: JSON.stringify({ email }),
    }),

  postAccountsUpdate: (body: { email: string; name?: string; company?: string }) =>
    request<{ message: string; success: boolean }>('/accounts/update', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  postSendEmail: (body: {
    sender: string
    receiver: string
    subject: string
    body: string
  }) => request<{ message: string; success: boolean }>('/send-email', { method: 'POST', body: JSON.stringify(body) }),

  postRecordReply: (body: { email: string; text: string }) =>
    request<{ message: string; success: boolean }>('/record-reply', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  postAddAccount: (body: {
    email: string
    password: string
    name?: string
    company?: string
  }) => request<{ message: string; success: boolean }>('/accounts', { method: 'POST', body: JSON.stringify(body) }),
}

/**
 * Like postTestConnection but treats 401 as a normal failure with JSON body (backend behavior).
 */
export async function testConnectionSafe(email: string): Promise<{ message: string; success: boolean }> {
  const url = `${baseUrl()}/test-connection`
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email }),
  })
  const data = (await parseJson(res)) as { message?: string; success?: boolean }
  return {
    success: Boolean(data.success),
    message: String(data.message ?? (res.ok ? 'OK' : 'Request failed')),
  }
}
