import { useCallback, useEffect, useLayoutEffect, useReducer, useRef } from 'react'
import { ApiError, api, type StreamResult } from '../api/client'
import type { Conversation, Message, StreamEvent } from '../api/types'
import { nowIso, uuid } from '../lib/ids'
import { chatReducer, initialChatState } from './chatReducer'

type Starter = (onEvent: (e: StreamEvent, id: string | null) => void, signal: AbortSignal) => Promise<StreamResult>

export interface ChatCallbacks {
  /** A conversation was created, renamed by its first message, or had activity. */
  onActivity: (summary: { id: string; title: string; updated_at: string }) => void
  /** The chat created a conversation and wants the URL to follow. */
  onCreated: (id: string) => void
}

const RESUME_ATTEMPTS = 3

function placeholder(): Message {
  return { id: uuid(), role: 'assistant', content: '', created_at: nowIso(), status: 'streaming' }
}

function describe(e: unknown): { code: string; message: string } {
  if (e instanceof ApiError) return { code: e.code, message: e.message }
  return { code: 'unknown', message: 'Something went wrong. Please try again.' }
}

export function useChat(conversationId: string | null, callbacks: ChatCallbacks) {
  const [state, dispatch] = useReducer(chatReducer, initialChatState)
  // Async handlers read the latest state and callbacks through refs, synced after each commit.
  const stateRef = useRef(state)
  const callbacksRef = useRef(callbacks)
  useLayoutEffect(() => {
    stateRef.current = state
    callbacksRef.current = callbacks
  })
  const abortRef = useRef<AbortController | null>(null)

  // Deltas arrive faster than the screen refreshes; render at most once a frame.
  const pendingText = useRef('')
  const frame = useRef<number | null>(null)
  const flushDeltas = useCallback(() => {
    if (frame.current !== null) cancelAnimationFrame(frame.current)
    frame.current = null
    if (pendingText.current) {
      dispatch({ type: 'delta', text: pendingText.current })
      pendingText.current = ''
    }
  }, [])

  const handleEvent = useCallback(
    (event: StreamEvent) => {
      switch (event.type) {
        case 'start':
          dispatch({ type: 'start', event: event.data })
          callbacksRef.current.onActivity({ id: event.data.conversation_id, title: event.data.conversation_title, updated_at: nowIso() })
          break
        case 'started':
          dispatch({ type: 'worker_started' })
          break
        case 'phase':
          dispatch({ type: 'reasoning' })
          break
        case 'delta':
          pendingText.current += event.data.text
          if (frame.current === null) frame.current = requestAnimationFrame(flushDeltas)
          break
        case 'error':
          flushDeltas()
          dispatch({ type: 'worker_error', error: event.data })
          break
        case 'done':
          flushDeltas()
          break
        case 'final':
          flushDeltas()
          dispatch({ type: 'final', message: event.data.message })
          break
      }
    },
    [flushDeltas],
  )

  const reload = useCallback(async (id: string) => {
    try {
      dispatch({ type: 'loaded', conversation: await api.getConversation(id) })
    } catch {
      /* keep what we have; the next action will surface errors */
    }
  }, [])

  /** Run a stream to completion, resuming once or twice if the connection drops. */
  const run = useCallback(
    async (start: Starter, previous: Conversation | null) => {
      abortRef.current?.abort()
      const controller = new AbortController()
      abortRef.current = controller
      let lastId: string | null = null
      let generationId: string | null = null
      const onEvent = (e: StreamEvent, id: string | null) => {
        if (id) lastId = id
        if (e.type === 'start') generationId = e.data.generation_id
        handleEvent(e)
      }

      let completed = false
      try {
        completed = (await start(onEvent, controller.signal)).completed
      } catch (e) {
        if (controller.signal.aborted) return
        if (e instanceof ApiError && e.status > 0) {
          // Refused before streaming (validation, busy, rate limit): roll back.
          dispatch({ type: 'rejected', previous, notice: describe(e) })
          return false
        }
        if (!generationId) {
          dispatch({ type: 'rejected', previous, notice: describe(e) })
          return false
        }
      }

      for (let attempt = 0; !completed && generationId && attempt < RESUME_ATTEMPTS; attempt++) {
        if (controller.signal.aborted) return
        await new Promise((r) => setTimeout(r, 500 * 2 ** attempt))
        try {
          completed = (await api.resume(generationId, lastId, onEvent, controller.signal)).completed
        } catch {
          /* try again */
        }
      }
      if (controller.signal.aborted) return
      flushDeltas()
      if (!completed) {
        const id = stateRef.current.conversation?.id
        if (id) await reload(id)
      }
      dispatch({ type: 'stream_ended' })
      return true
    },
    [flushDeltas, handleEvent, reload],
  )

  // Load the conversation named in the URL (unless we just created it).
  useEffect(() => {
    if (conversationId === stateRef.current.conversation?.id) return
    abortRef.current?.abort()
    if (!conversationId) {
      dispatch({ type: 'reset' })
      return
    }
    let ignore = false
    dispatch({ type: 'loading' })
    api
      .getConversation(conversationId)
      .then((conversation) => {
        if (ignore) return
        dispatch({ type: 'loaded', conversation })
        const last = conversation.messages[conversation.messages.length - 1]
        if (last?.role === 'assistant' && last.status === 'streaming' && last.generation_id) {
          const gid = last.generation_id
          dispatch({ type: 'resume', generationId: gid, messageId: last.id })
          void run((onEvent, signal) => api.resume(gid, null, onEvent, signal), conversation)
        }
      })
      .catch((e) => !ignore && dispatch({ type: 'load_failed', ...describe(e) }))
    return () => {
      ignore = true
    }
  }, [conversationId, run])

  useEffect(() => () => abortRef.current?.abort(), [])

  const send = useCallback(
    async (text: string): Promise<boolean> => {
      let conv = stateRef.current.conversation
      if (!conv) {
        try {
          conv = await api.createConversation()
        } catch (e) {
          dispatch({ type: 'notice', notice: describe(e) })
          return false
        }
        dispatch({ type: 'loaded', conversation: conv })
        callbacksRef.current.onCreated(conv.id)
      }
      const clientId = uuid()
      const user: Message = { id: clientId, client_message_id: clientId, role: 'user', content: text, created_at: nowIso(), status: 'complete' }
      dispatch({ type: 'optimistic', mode: 'send', user, placeholder: placeholder() })
      const cid = conv.id
      const ok = await run((onEvent, signal) => api.sendMessage(cid, text, clientId, onEvent, signal), conv)
      return ok !== false
    },
    [run],
  )

  const regenerate = useCallback(async () => {
    const conv = stateRef.current.conversation
    if (!conv) return
    dispatch({ type: 'optimistic', mode: 'regenerate', placeholder: placeholder() })
    await run((onEvent, signal) => api.regenerate(conv.id, onEvent, signal), conv)
  }, [run])

  const edit = useCallback(
    async (messageId: string, text: string) => {
      const conv = stateRef.current.conversation
      const original = conv?.messages.find((m) => m.id === messageId)
      if (!conv || !original) return
      dispatch({ type: 'optimistic', mode: 'edit', editId: messageId, user: { ...original, content: text, edited: true }, placeholder: placeholder() })
      await run((onEvent, signal) => api.editMessage(conv.id, messageId, text, onEvent, signal), conv)
    },
    [run],
  )

  const stop = useCallback(async () => {
    const gen = stateRef.current.generation
    if (!gen?.id) return
    dispatch({ type: 'stopping' })
    try {
      await api.cancel(gen.id)
    } catch (e) {
      dispatch({ type: 'notice', notice: describe(e) })
    }
  }, [])

  const dismissNotice = useCallback(() => dispatch({ type: 'notice', notice: null }), [])
  const renamed = useCallback((title: string) => dispatch({ type: 'renamed', title }), [])

  return { state, send, regenerate, edit, stop, dismissNotice, renamed }
}
