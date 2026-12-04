import type { Conversation, Message, StartEvent } from '../api/types'
import { chatReducer, initialChatState, type ChatState } from './chatReducer'

const msg = (over: Partial<Message>): Message => ({ id: 'x', role: 'user', content: '', created_at: '2026-01-01T00:00:00Z', status: 'complete', ...over })
const conv = (messages: Message[] = []): Conversation => ({ id: 'c1', user_id: 'u', title: 'New conversation', title_source: 'none', created_at: '', updated_at: '', messages })
const loaded = (messages: Message[] = []): ChatState => ({ ...initialChatState, conversation: conv(messages) })

describe('chatReducer', () => {
  it('runs a send from optimistic message to persisted reply', () => {
    const user = msg({ id: 'tmp-user', client_message_id: 'tmp-user', content: 'Hello' })
    const placeholder = msg({ id: 'tmp-bot', role: 'assistant', status: 'streaming' })
    let s = chatReducer(loaded(), { type: 'optimistic', mode: 'send', user, placeholder })
    expect(s.generation?.phase).toBe('connecting')
    expect(s.conversation?.messages.map((m) => m.id)).toEqual(['tmp-user', 'tmp-bot'])

    const start: StartEvent = {
      generation_id: 'g1', conversation_id: 'c1', conversation_title: 'Hello', resumed: false,
      user_message: msg({ id: 'u1', client_message_id: 'tmp-user', content: 'Hello' }),
      assistant_message: msg({ id: 'a1', role: 'assistant', status: 'streaming' }),
    }
    s = chatReducer(s, { type: 'start', event: start })
    expect(s.conversation?.title).toBe('Hello')
    expect(s.conversation?.messages.map((m) => m.id)).toEqual(['u1', 'a1'])
    expect(s.generation).toMatchObject({ id: 'g1', messageId: 'a1', phase: 'queued' })

    s = chatReducer(s, { type: 'worker_started' })
    s = chatReducer(s, { type: 'reasoning' })
    expect(s.generation?.phase).toBe('reasoning')
    s = chatReducer(s, { type: 'delta', text: 'Hi ' })
    s = chatReducer(s, { type: 'delta', text: 'there' })
    expect(s.generation?.phase).toBe('writing')
    expect(s.conversation?.messages[1]?.content).toBe('Hi there')

    s = chatReducer(s, { type: 'final', message: msg({ id: 'a1', role: 'assistant', content: 'Hi there', status: 'complete' }) })
    expect(s.generation).toBeNull()
    expect(s.conversation?.messages[1]?.status).toBe('complete')
  })

  it('rolls back when the server refuses the request', () => {
    const before = loaded([msg({ id: 'u0', content: 'earlier' })])
    let s = chatReducer(before, { type: 'optimistic', mode: 'send', user: msg({ id: 't' }), placeholder: msg({ id: 'p', role: 'assistant' }) })
    s = chatReducer(s, { type: 'rejected', previous: before.conversation, notice: { code: 'rate_limited', message: 'Slow down' } })
    expect(s.conversation?.messages.map((m) => m.id)).toEqual(['u0'])
    expect(s.generation).toBeNull()
    expect(s.notice?.code).toBe('rate_limited')
  })

  it('regenerate replaces the trailing reply', () => {
    const s = chatReducer(loaded([msg({ id: 'u' }), msg({ id: 'a', role: 'assistant' })]), {
      type: 'optimistic', mode: 'regenerate', placeholder: msg({ id: 'p', role: 'assistant', status: 'streaming' }),
    })
    expect(s.conversation?.messages.map((m) => m.id)).toEqual(['u', 'p'])
  })

  it('edit truncates everything after the edited message', () => {
    const s = chatReducer(loaded([msg({ id: 'u1' }), msg({ id: 'a1', role: 'assistant' }), msg({ id: 'u2' }), msg({ id: 'a2', role: 'assistant' })]), {
      type: 'optimistic', mode: 'edit', editId: 'u1', user: msg({ id: 'u1', content: 'better' }), placeholder: msg({ id: 'p', role: 'assistant' }),
    })
    expect(s.conversation?.messages.map((m) => m.id)).toEqual(['u1', 'p'])
    expect(s.conversation?.messages[0]?.content).toBe('better')
  })

  it('keeps showing "stopping" while late deltas arrive', () => {
    let s = chatReducer(loaded(), { type: 'optimistic', mode: 'send', user: msg({ id: 't' }), placeholder: msg({ id: 'p', role: 'assistant' }) })
    s = chatReducer(s, { type: 'stopping' })
    s = chatReducer(s, { type: 'delta', text: 'late' })
    expect(s.generation?.phase).toBe('stopping')
  })
})
