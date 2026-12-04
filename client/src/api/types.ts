// Mirrors server/src/schema.py.

export type Role = 'user' | 'assistant'
export type MessageStatus = 'complete' | 'streaming' | 'cancelled' | 'error' | 'interrupted'
export type ReasoningEffort = 'low' | 'medium' | 'high'

export interface Usage {
  prompt_tokens: number | null
  completion_tokens: number | null
  reasoning_tokens: number | null
}

export interface Timing {
  queue_ms: number | null
  ttft_ms: number | null
  total_ms: number | null
}

export interface ContextInfo {
  included_messages: number
  omitted_messages: number
  estimated_tokens: number
  first_message_id: string | null
}

export interface MessageError {
  code: string
  message: string
  retryable: boolean
}

export interface Message {
  id: string
  role: Role
  content: string
  created_at: string
  status: MessageStatus
  client_message_id?: string | null
  generation_id?: string | null
  model?: string | null
  finish_reason?: string | null
  usage?: Usage | null
  timing?: Timing | null
  context?: ContextInfo | null
  error?: MessageError | null
  edited?: boolean
}

export interface Conversation {
  id: string
  user_id: string
  title: string
  title_source: 'auto' | 'user' | 'none'
  created_at: string
  updated_at: string
  messages: Message[]
}

export interface ConversationSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count: number
  snippet?: string | null
}

export interface Preferences {
  reasoning_effort: ReasoningEffort
  custom_instructions: string
}

export interface User {
  id: string
  name: string
  created_at: string
  preferences: Preferences
}

export interface ModelInfo {
  id: string
  provider?: string
  name?: string
  context_window?: number
  max_completion_tokens?: number
  owned_by?: string
  model_card?: string
  input_modalities?: string[]
}

export interface Meta {
  model: ModelInfo | null
  workers_online: number
  limits: {
    max_message_chars: number
    context_token_budget: number
    max_completion_tokens: number
    max_custom_instructions_chars: number
    retention_days: number
  }
  reasoning_efforts: ReasoningEffort[]
}

// ---- Stream events (server/src/routes/generations.py) ----------------------

export interface StartEvent {
  generation_id: string
  conversation_id: string
  conversation_title: string
  user_message: Message
  assistant_message: Message
  resumed: boolean
}

export type StreamEvent =
  | { type: 'start'; data: StartEvent }
  | { type: 'started'; data: { worker: string; model: string; queue_ms: number | null } }
  | { type: 'phase'; data: { phase: 'reasoning' } }
  | { type: 'delta'; data: { text: string } }
  | { type: 'done'; data: { finish_reason: string } }
  | { type: 'error'; data: MessageError }
  | { type: 'final'; data: { message: Message } }
