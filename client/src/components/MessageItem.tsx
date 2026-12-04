import { memo, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import type { Message } from '../api/types'
import type { Phase } from '../hooks/chatReducer'
import { copyText } from '../lib/clipboard'
import { formatDateTime, formatTime } from '../lib/dates'
import { IconAlert, IconCheck, IconCopy, IconInfo, IconPencil, IconRefresh } from './Icons'
import { APP_NAME, LogoMark } from './Logo'
import { Markdown } from './Markdown'

interface Props {
  message: Message
  userName: string
  phase: Phase | null // set only for the reply being generated
  phaseStartedAt: number | null
  canRegenerate: boolean
  canEdit: boolean
  laterMessages: number
  onRegenerate: () => void
  onEdit: (id: string, text: string) => void
  maxChars: number
}

function useElapsed(since: number | null): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (since === null) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [since])
  return since === null ? 0 : Math.max(0, Math.floor((now - since) / 1000))
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      className="icon-btn"
      aria-label={copied ? 'Copied' : label}
      title={copied ? 'Copied' : label}
      onClick={async () => {
        if (await copyText(text)) {
          setCopied(true)
          setTimeout(() => setCopied(false), 1600)
        }
      }}
    >
      {copied ? <IconCheck size={16} /> : <IconCopy size={16} />}
    </button>
  )
}

function PhaseLine({ phase, startedAt }: { phase: Phase; startedAt: number | null }) {
  const elapsed = useElapsed(startedAt)
  if (phase === 'writing') return null
  const text = {
    connecting: 'Sending…',
    queued: elapsed >= 5 ? 'Waiting for an available worker…' : 'Waiting for the model…',
    reasoning: 'Reasoning…',
    stopping: 'Stopping…',
  }[phase]
  return (
    <p className="phase-line">
      {text}
      {elapsed >= 2 && phase !== 'stopping' ? <span className="phase-elapsed">{elapsed}s</span> : null}
    </p>
  )
}

function Details({ message }: { message: Message }) {
  const rows: [string, string][] = []
  if (message.model) rows.push(['Model', message.model])
  const u = message.usage
  if (u?.prompt_tokens != null) rows.push(['Input tokens', u.prompt_tokens.toLocaleString()])
  if (u?.completion_tokens != null)
    rows.push(['Output tokens', `${u.completion_tokens.toLocaleString()}${u.reasoning_tokens ? ` (${u.reasoning_tokens.toLocaleString()} reasoning)` : ''}`])
  const t = message.timing
  if (t?.ttft_ms != null) rows.push(['First token', `${(t.ttft_ms / 1000).toFixed(2)} s`])
  if (t?.total_ms != null) rows.push(['Total time', `${(t.total_ms / 1000).toFixed(2)} s`])
  if (t?.queue_ms != null) rows.push(['Queue wait', `${t.queue_ms.toLocaleString()} ms`])
  const c = message.context
  if (c) rows.push(['Context', `${c.included_messages} message${c.included_messages === 1 ? '' : 's'}${c.omitted_messages ? `, ${c.omitted_messages} older left out` : ''}`])
  if (message.finish_reason) rows.push(['Finish reason', message.finish_reason])
  rows.push(['Created', formatDateTime(message.created_at)])
  return (
    <dl className="msg-details">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
      <p className="msg-details-note">Measured by the server for this reply.</p>
    </dl>
  )
}

function EditForm({ message, laterMessages, maxChars, onCancel, onSave }: { message: Message; laterMessages: number; maxChars: number; onCancel: () => void; onSave: (text: string) => void }) {
  const [text, setText] = useState(message.content)
  const ref = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    const el = ref.current
    if (el) {
      el.focus()
      el.setSelectionRange(el.value.length, el.value.length)
    }
  }, [])
  const trimmed = text.trim()
  const tooLong = trimmed.length > maxChars
  function submit(e: FormEvent) {
    e.preventDefault()
    if (trimmed && !tooLong) onSave(trimmed)
  }
  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Escape') onCancel()
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) submit(e)
  }
  return (
    <form className="edit-form" onSubmit={submit}>
      <label htmlFor={`edit-${message.id}`} className="visually-hidden">
        Edit message
      </label>
      <textarea id={`edit-${message.id}`} ref={ref} className="edit-input" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKeyDown} rows={3} />
      {laterMessages > 0 && (
        <p className="edit-note">
          Sending this edit replaces the {laterMessages} message{laterMessages === 1 ? '' : 's'} after it.
        </p>
      )}
      {tooLong && <p className="field-error">Messages are limited to {maxChars.toLocaleString()} characters.</p>}
      <div className="edit-actions">
        <button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary btn-sm" disabled={!trimmed || tooLong || trimmed === message.content}>
          Send edit
        </button>
      </div>
    </form>
  )
}

export const MessageItem = memo(function MessageItem(props: Props) {
  const { message, userName, phase, phaseStartedAt, canRegenerate, canEdit, laterMessages, onRegenerate, onEdit, maxChars } = props
  const [editing, setEditing] = useState(false)
  const [showDetails, setShowDetails] = useState(false)
  const time = formatTime(message.created_at)

  if (message.role === 'user') {
    return (
      <li className="msg msg-user">
        <h3 className="visually-hidden">{userName} said:</h3>
        {editing ? (
          <EditForm
            message={message}
            laterMessages={laterMessages}
            maxChars={maxChars}
            onCancel={() => setEditing(false)}
            onSave={(text) => {
              setEditing(false)
              onEdit(message.id, text)
            }}
          />
        ) : (
          <>
            <div className="user-bubble">{message.content}</div>
            <div className="msg-actions msg-actions-user">
              {message.edited && <span className="msg-flag">Edited</span>}
              {time && (
                <time className="msg-time" dateTime={message.created_at}>
                  {time}
                </time>
              )}
              <CopyButton text={message.content} label="Copy message" />
              {canEdit && (
                <button type="button" className="icon-btn" aria-label="Edit message" title="Edit message" onClick={() => setEditing(true)}>
                  <IconPencil size={16} />
                </button>
              )}
            </div>
          </>
        )}
      </li>
    )
  }

  const generating = phase !== null
  const failed = message.status === 'error' || message.status === 'interrupted'
  // The latest reply keeps its actions in view; earlier ones reveal them on hover or focus.
  const pinned = canRegenerate || failed
  return (
    <li className="msg msg-assistant" aria-busy={generating || undefined}>
      <div className="msg-avatar" aria-hidden="true">
        <LogoMark size={20} active={generating} />
      </div>
      <div className="msg-body">
        <h3 className="visually-hidden">{APP_NAME} said:</h3>
        {message.content && <Markdown text={message.content} streaming={generating && phase === 'writing'} />}
        {generating && <PhaseLine phase={phase} startedAt={phaseStartedAt} />}

        {!generating && message.status === 'cancelled' && <p className="msg-note">Stopped. {message.content ? 'The partial reply is kept.' : 'No text was generated.'}</p>}
        {!generating && message.status === 'complete' && message.finish_reason === 'length' && (
          <p className="msg-note">The reply reached the length limit and may be cut off. Ask the assistant to continue.</p>
        )}
        {failed && message.error && (
          <div className="msg-error" role={generating ? undefined : 'alert'}>
            <IconAlert size={16} />
            <span>{message.error.message}</span>
          </div>
        )}

        {!generating && (
          <div className={`msg-actions${pinned ? ' is-pinned' : ''}`}>
            {message.content && <CopyButton text={message.content} label="Copy reply" />}
            {canRegenerate && (
              <button type="button" className={failed ? 'btn btn-ghost btn-sm' : 'icon-btn'} aria-label={failed ? undefined : 'Regenerate reply'} title="Regenerate reply" onClick={onRegenerate}>
                <IconRefresh size={16} />
                {failed && <span>Retry</span>}
              </button>
            )}
            {(message.usage || message.timing || message.context) && (
              <button type="button" className="icon-btn" aria-expanded={showDetails} aria-label="Reply details" title="Reply details" onClick={() => setShowDetails((v) => !v)}>
                <IconInfo size={16} />
              </button>
            )}
            {time && (
              <time className="msg-time" dateTime={message.created_at} title={formatDateTime(message.created_at)}>
                {time}
              </time>
            )}
          </div>
        )}
        {showDetails && !generating && <Details message={message} />}
      </div>
    </li>
  )
})
