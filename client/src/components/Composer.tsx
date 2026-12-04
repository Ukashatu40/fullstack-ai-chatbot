import { forwardRef, useImperativeHandle, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { IconArrowUp, IconStop } from './Icons'

export interface ComposerHandle {
  focus: () => void
  setText: (text: string) => void
}

interface Props {
  busy: boolean // a reply is being generated
  canStop: boolean // the server has confirmed the generation, so Stop can reach it
  disabled: boolean
  disabledReason?: string
  placeholder?: string
  maxChars: number
  onSend: (text: string) => Promise<boolean>
  onStop: () => void
}

const MAX_HEIGHT = 240

export const Composer = forwardRef<ComposerHandle, Props>(function Composer({ busy, canStop, disabled, disabledReason, placeholder = 'Ask anything…', maxChars, onSend, onStop }, handle) {
  const [text, setText] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)

  useImperativeHandle(handle, () => ({
    focus: () => ref.current?.focus(),
    setText: (value: string) => {
      setText(value)
      requestAnimationFrame(() => ref.current?.focus())
    },
  }))

  // Grow with the content up to a limit, then scroll.
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`
  }, [text])

  const trimmed = text.trim()
  const over = trimmed.length - maxChars
  const nearLimit = trimmed.length > maxChars * 0.8
  const canSend = !busy && !disabled && trimmed.length > 0 && over <= 0

  async function submit(e?: FormEvent) {
    e?.preventDefault()
    if (!canSend) return
    const sent = trimmed
    setText('')
    if (!(await onSend(sent))) {
      // The server refused it: give the text back rather than lose it.
      setText((current) => (current ? current : sent))
    }
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void submit()
    } else if (e.key === 'Escape' && busy && canStop) {
      e.preventDefault()
      onStop()
    }
  }

  const hintId = 'composer-hint'
  return (
    <form className="composer" onSubmit={submit} aria-label="Send a message">
      <div className={`composer-box${over > 0 ? ' is-invalid' : ''}${disabled ? ' is-disabled' : ''}`}>
        <label htmlFor="composer-input" className="visually-hidden">
          Message
        </label>
        <textarea
          id="composer-input"
          ref={ref}
          className="composer-input"
          rows={1}
          value={text}
          placeholder={disabled ? (disabledReason ?? 'Unavailable') : placeholder}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          aria-describedby={hintId}
          aria-invalid={over > 0 || undefined}
          disabled={disabled}
          spellCheck
          enterKeyHint="send"
        />
        <div className="composer-bar">
          <span id={hintId} className={`composer-hint${over > 0 ? ' is-error' : ''}`} aria-live="polite">
            {over > 0
              ? `${over.toLocaleString()} characters over the ${maxChars.toLocaleString()} limit`
              : nearLimit
                ? `${(maxChars - trimmed.length).toLocaleString()} characters left`
                : busy
                  ? canStop
                    ? <span className="kbd-hint"><kbd>Esc</kbd> to stop</span>
                    : ''
                  : <span className="kbd-hint"><kbd>Enter</kbd> to send, <kbd>Shift</kbd> + <kbd>Enter</kbd> for a new line</span>}
          </span>
          {busy ? (
            <button type="button" className="send-btn stop-btn" onClick={onStop} disabled={!canStop} aria-label="Stop generating" title="Stop generating">
              <IconStop size={18} />
            </button>
          ) : (
            <button type="submit" className="send-btn" disabled={!canSend} aria-label="Send message" title="Send message">
              <IconArrowUp size={18} />
            </button>
          )}
        </div>
      </div>
    </form>
  )
})
