import { SSEParser } from './sse'
import type {
  Conversation,
  ConversationSummary,
  Meta,
  Preferences,
  StreamEvent,
  User,
} from './types'

const API_URL = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const KEY_STORAGE = 'tessel.accessKey'

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly retryable: boolean
  readonly retryAfter: number | null
  readonly requestId: string | null

  constructor(status: number, code: string, message: string, opts: { retryable?: boolean; retryAfter?: number | null; requestId?: string | null } = {}) {
    super(message)
    this.status = status
    this.code = code
    this.retryable = opts.retryable ?? false
    this.retryAfter = opts.retryAfter ?? null
    this.requestId = opts.requestId ?? null
  }
}

export const accessKey = {
  get: () => localStorage.getItem(KEY_STORAGE),
  set: (key: string) => localStorage.setItem(KEY_STORAGE, key),
  clear: () => localStorage.removeItem(KEY_STORAGE),
}

function headers(json: boolean): HeadersInit {
  const h: Record<string, string> = {}
  const key = accessKey.get()
  if (key) h.Authorization = `Bearer ${key}`
  if (json) h['Content-Type'] = 'application/json'
  return h
}

async function toApiError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => null)
  const err = body?.error
  const retryAfter = Number(response.headers.get('Retry-After')) || null
  if (err?.code) {
    return new ApiError(response.status, err.code, err.message, {
      retryable: err.retryable,
      retryAfter,
      requestId: err.request_id,
    })
  }
  return new ApiError(response.status, 'http_error', `The server returned an error (${response.status}). Please try again.`, {
    retryable: response.status >= 500,
  })
}

async function send(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  let response: Response
  try {
    response = await fetch(`${API_URL}${path}`, {
      method,
      headers: headers(body !== undefined),
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, 'network_error', "Can't reach the server. Check your connection and try again.", { retryable: true })
  }
  if (!response.ok) throw await toApiError(response)
  return response
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await send(method, path, body)
  // 202/204 responses (cancel, delete) have no body.
  const text = await response.text()
  return (text ? JSON.parse(text) : undefined) as T
}

export interface StreamResult {
  /** True when the stream ended with the persisted `final` event. */
  completed: boolean
  lastEventId: string | null
}

/**
 * Open an SSE stream and call `onEvent` for each event. Resolves when the
 * stream ends; rejects with ApiError if the request is refused (4xx/5xx)
 * or the connection breaks.
 */
async function stream(method: string, path: string, body: unknown, onEvent: (e: StreamEvent, id: string | null) => void, signal?: AbortSignal): Promise<StreamResult> {
  const response = await send(method, path, body, signal)
  if (!response.body) throw new ApiError(0, 'network_error', 'The response could not be streamed.', { retryable: true })
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  const parser = new SSEParser()
  let lastEventId: string | null = null
  let completed = false
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      for (const frame of parser.push(value)) {
        if (frame.id) lastEventId = frame.id
        const event = { type: frame.event, data: JSON.parse(frame.data) } as StreamEvent
        onEvent(event, frame.id)
        if (event.type === 'final') completed = true
      }
    }
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, 'stream_broken', 'The connection dropped while the reply was streaming.', { retryable: true })
  }
  return { completed, lastEventId }
}

export const api = {
  createSession: (name: string) => json<{ user: User; access_key: string }>('POST', '/api/session', { name }),
  me: () => json<User>('GET', '/api/me'),
  updateMe: (patch: { name?: string; preferences?: Partial<Preferences> }) => json<User>('PATCH', '/api/me', patch),
  deleteMe: () => json<void>('DELETE', '/api/me'),
  meta: () => json<Meta>('GET', '/api/meta'),

  listConversations: (q?: string) =>
    json<{ items: ConversationSummary[] }>('GET', `/api/conversations${q ? `?q=${encodeURIComponent(q)}` : ''}`).then((r) => r.items),
  createConversation: () => json<Conversation>('POST', '/api/conversations'),
  getConversation: (id: string) => json<Conversation>('GET', `/api/conversations/${encodeURIComponent(id)}`),
  renameConversation: (id: string, title: string) => json<{ id: string; title: string }>('PATCH', `/api/conversations/${encodeURIComponent(id)}`, { title }),
  deleteConversation: (id: string) => json<void>('DELETE', `/api/conversations/${encodeURIComponent(id)}`),

  sendMessage: (cid: string, content: string, clientMessageId: string, onEvent: (e: StreamEvent, id: string | null) => void, signal?: AbortSignal) =>
    stream('POST', `/api/conversations/${encodeURIComponent(cid)}/messages`, { content, client_message_id: clientMessageId }, onEvent, signal),
  regenerate: (cid: string, onEvent: (e: StreamEvent, id: string | null) => void, signal?: AbortSignal) =>
    stream('POST', `/api/conversations/${encodeURIComponent(cid)}/regenerate`, undefined, onEvent, signal),
  editMessage: (cid: string, mid: string, content: string, onEvent: (e: StreamEvent, id: string | null) => void, signal?: AbortSignal) =>
    stream('POST', `/api/conversations/${encodeURIComponent(cid)}/messages/${encodeURIComponent(mid)}/edit`, { content }, onEvent, signal),
  resume: (gid: string, after: string | null, onEvent: (e: StreamEvent, id: string | null) => void, signal?: AbortSignal) =>
    stream('GET', `/api/generations/${encodeURIComponent(gid)}/events?after=${encodeURIComponent(after ?? '0-0')}`, undefined, onEvent, signal),
  cancel: (gid: string) => json<void>('POST', `/api/generations/${encodeURIComponent(gid)}/cancel`),
}
