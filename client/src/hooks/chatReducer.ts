import type { Conversation, Message, MessageError, StartEvent } from '../api/types'

/**
 * What the UI says while a reply is pending. Each value maps to something the
 * server actually reported, so the UI never claims work that isn't happening:
 *   connecting  request sent, server hasn't accepted it yet
 *   queued      accepted and waiting for a worker
 *   reasoning   the model is producing (hidden) reasoning tokens
 *   writing     answer text is arriving
 *   stopping    the user pressed Stop and we're waiting for confirmation
 */
export type Phase = 'connecting' | 'queued' | 'reasoning' | 'writing' | 'stopping'

export interface Generation {
  id: string | null
  messageId: string
  phase: Phase
  startedAt: number
}

export interface Notice {
  message: string
  code: string
}

export interface ChatState {
  conversation: Conversation | null
  loading: boolean
  loadError: { code: string; message: string } | null
  generation: Generation | null
  notice: Notice | null
}

export const initialChatState: ChatState = {
  conversation: null,
  loading: false,
  loadError: null,
  generation: null,
  notice: null,
}

export type ChatAction =
  | { type: 'reset' }
  | { type: 'loading' }
  | { type: 'loaded'; conversation: Conversation }
  | { type: 'load_failed'; code: string; message: string }
  | { type: 'optimistic'; mode: 'send' | 'regenerate' | 'edit'; user?: Message; placeholder: Message; editId?: string }
  | { type: 'start'; event: StartEvent }
  | { type: 'resume'; generationId: string; messageId: string }
  | { type: 'worker_started' }
  | { type: 'reasoning' }
  | { type: 'delta'; text: string }
  | { type: 'worker_error'; error: MessageError }
  | { type: 'final'; message: Message }
  | { type: 'stopping' }
  | { type: 'stream_ended' }
  | { type: 'rejected'; previous: Conversation | null; notice: Notice }
  | { type: 'notice'; notice: Notice | null }
  | { type: 'renamed'; title: string }

function updateMessage(conv: Conversation, id: string, update: (m: Message) => Message): Conversation {
  return { ...conv, messages: conv.messages.map((m) => (m.id === id ? update(m) : m)) }
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  const conv = state.conversation
  const gen = state.generation
  switch (action.type) {
    case 'reset':
      return initialChatState
    case 'loading':
      return { ...initialChatState, loading: true }
    case 'loaded':
      return { ...state, conversation: action.conversation, loading: false, loadError: null }
    case 'load_failed':
      return { ...state, loading: false, loadError: { code: action.code, message: action.message } }

    case 'optimistic': {
      if (!conv) return state
      let messages = conv.messages
      if (action.mode === 'send' && action.user) {
        messages = [...messages, action.user]
      } else if (action.mode === 'regenerate') {
        while (messages.length && messages[messages.length - 1]!.role === 'assistant') messages = messages.slice(0, -1)
      } else if (action.mode === 'edit' && action.editId && action.user) {
        const index = messages.findIndex((m) => m.id === action.editId)
        if (index >= 0) messages = [...messages.slice(0, index), action.user]
      }
      return {
        ...state,
        notice: null,
        conversation: { ...conv, messages: [...messages, action.placeholder] },
        generation: { id: null, messageId: action.placeholder.id, phase: 'connecting', startedAt: Date.now() },
      }
    }

    case 'start': {
      if (!conv || !gen) return state
      const { user_message, assistant_message, conversation_title, generation_id } = action.event
      // Swap the optimistic messages for the server's copies (real ids).
      const messages = conv.messages.filter((m) => m.id !== gen.messageId && m.id !== user_message.client_message_id && m.id !== user_message.id)
      return {
        ...state,
        conversation: { ...conv, title: conversation_title, messages: [...messages, user_message, assistant_message] },
        generation: { ...gen, id: generation_id, messageId: assistant_message.id, phase: gen.phase === 'stopping' ? 'stopping' : 'queued' },
      }
    }

    case 'resume': {
      if (!conv) return state
      return {
        ...state,
        conversation: updateMessage(conv, action.messageId, (m) => ({ ...m, content: '' })),
        generation: { id: action.generationId, messageId: action.messageId, phase: 'queued', startedAt: Date.now() },
      }
    }

    case 'worker_started':
      return gen && gen.phase !== 'stopping' ? { ...state, generation: { ...gen, phase: gen.phase === 'queued' ? 'reasoning' : gen.phase } } : state
    case 'reasoning':
      return gen && gen.phase !== 'stopping' && gen.phase !== 'writing' ? { ...state, generation: { ...gen, phase: 'reasoning' } } : state

    case 'delta': {
      if (!conv || !gen) return state
      return {
        ...state,
        conversation: updateMessage(conv, gen.messageId, (m) => ({ ...m, content: m.content + action.text })),
        generation: gen.phase === 'stopping' ? gen : { ...gen, phase: 'writing' },
      }
    }

    case 'worker_error': {
      if (!conv || !gen) return state
      return { ...state, conversation: updateMessage(conv, gen.messageId, (m) => ({ ...m, status: 'error', error: action.error })) }
    }

    case 'final': {
      if (!conv) return state
      return {
        ...state,
        conversation: updateMessage(conv, action.message.id, () => action.message),
        generation: gen && gen.messageId === action.message.id ? null : gen,
      }
    }

    case 'stopping':
      return gen ? { ...state, generation: { ...gen, phase: 'stopping' } } : state
    case 'stream_ended':
      return { ...state, generation: null }

    case 'rejected':
      // The server refused the request: put the conversation back as it was.
      return { ...state, conversation: action.previous, generation: null, notice: action.notice }

    case 'notice':
      return { ...state, notice: action.notice }
    case 'renamed':
      return conv ? { ...state, conversation: { ...conv, title: action.title } } : state
  }
}
