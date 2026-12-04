import { useEffect, useRef, useState, type FormEvent } from 'react'
import { accessKey, api } from '../api/client'
import type { Meta, ReasoningEffort, User } from '../api/types'
import type { ThemePreference } from '../hooks/useTheme'
import { copyText } from '../lib/clipboard'
import { IconClose, IconExternal } from './Icons'
import { APP_NAME } from './Logo'

interface Props {
  open: boolean
  user: User
  meta: Meta | null
  theme: ThemePreference
  onTheme: (t: ThemePreference) => void
  onUserChange: (u: User) => void
  onDeleteWorkspace: () => void
  onSignOut: () => void
  onClose: () => void
}

const DEPTHS: { value: ReasoningEffort; label: string; hint: string }[] = [
  { value: 'low', label: 'Fast', hint: 'Brief reasoning. Quickest replies; best for most questions.' },
  { value: 'medium', label: 'Balanced', hint: 'More reasoning before answering. Slower.' },
  { value: 'high', label: 'Thorough', hint: 'Longest reasoning, for hard problems. Slowest, and uses more of the rate limit.' },
]

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
const MOD = isMac ? '⌘' : 'Ctrl'

export function SettingsDialog({ open, user, meta, theme, onTheme, onUserChange, onDeleteWorkspace, onSignOut, onClose }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const [name, setName] = useState(user.name)
  const [instructions, setInstructions] = useState(user.preferences.custom_instructions)
  const [status, setStatus] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [saving, setSaving] = useState(false)
  const [revealKey, setRevealKey] = useState(false)
  const [keyCopied, setKeyCopied] = useState(false)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) {
      setName(user.name)
      setInstructions(user.preferences.custom_instructions)
      setStatus(null)
      setRevealKey(false)
      dialog.showModal()
    } else if (!open && dialog.open) dialog.close()
    // Reset fields only when the dialog opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  async function save(patch: Parameters<typeof api.updateMe>[0], message: string) {
    setSaving(true)
    setStatus(null)
    try {
      onUserChange(await api.updateMe(patch))
      setStatus({ kind: 'ok', text: message })
    } catch (e) {
      setStatus({ kind: 'error', text: (e as Error).message })
    } finally {
      setSaving(false)
    }
  }

  function saveProfile(e: FormEvent) {
    e.preventDefault()
    void save({ name: name.trim(), preferences: { custom_instructions: instructions.trim() } }, 'Saved.')
  }

  const maxInstructions = meta?.limits.max_custom_instructions_chars ?? 1000
  const key = accessKey.get() ?? ''
  const model = meta?.model

  return (
    <dialog ref={ref} className="dialog dialog-lg" aria-labelledby="settings-title" onClose={onClose}>
      <header className="dialog-head">
        <h2 id="settings-title" className="dialog-title">
          Settings
        </h2>
        <button type="button" className="icon-btn" aria-label="Close settings" onClick={onClose}>
          <IconClose />
        </button>
      </header>

      <div className="settings-scroll">
        <section className="settings-section" aria-labelledby="s-appearance">
          <h3 id="s-appearance">Appearance</h3>
          <fieldset className="segmented">
            <legend className="visually-hidden">Theme</legend>
            {(['system', 'dark', 'light'] as const).map((t) => (
              <label key={t} className="segment">
                <input type="radio" name="theme" value={t} checked={theme === t} onChange={() => onTheme(t)} />
                <span>{t === 'system' ? 'Match system' : t === 'dark' ? 'Dark' : 'Light'}</span>
              </label>
            ))}
          </fieldset>
        </section>

        <section className="settings-section" aria-labelledby="s-depth">
          <h3 id="s-depth">Response depth</h3>
          <p className="settings-help">How long the model reasons before answering (the provider’s <code>reasoning_effort</code> setting). Applies to your next message.</p>
          <fieldset className="depth-options" disabled={saving}>
            <legend className="visually-hidden">Response depth</legend>
            {DEPTHS.map((d) => (
              <label key={d.value} className="depth-option">
                <input
                  type="radio"
                  name="depth"
                  value={d.value}
                  checked={user.preferences.reasoning_effort === d.value}
                  onChange={() => void save({ preferences: { reasoning_effort: d.value } }, `Response depth set to ${d.label}.`)}
                />
                <span className="depth-label">{d.label}</span>
                <span className="depth-hint">{d.hint}</span>
              </label>
            ))}
          </fieldset>
        </section>

        <form className="settings-section" aria-labelledby="s-profile" onSubmit={saveProfile}>
          <h3 id="s-profile">Profile and instructions</h3>
          <label htmlFor="settings-name" className="label">
            Your name
          </label>
          <input id="settings-name" className="input" value={name} maxLength={60} autoComplete="given-name" onChange={(e) => setName(e.target.value)} />
          <label htmlFor="settings-instructions" className="label">
            Custom instructions
          </label>
          <p className="settings-help" id="instructions-help">
            Added to every conversation, e.g. “I’m a nurse; keep answers practical” or “Use British spelling”. Uses part of the context budget.
          </p>
          <textarea
            id="settings-instructions"
            className="input textarea"
            rows={4}
            maxLength={maxInstructions}
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            aria-describedby="instructions-help instructions-count"
          />
          <p id="instructions-count" className="char-count">
            {instructions.length.toLocaleString()} / {maxInstructions.toLocaleString()}
          </p>
          <div className="settings-actions">
            <button type="submit" className="btn btn-primary btn-sm" disabled={saving || !name.trim()}>
              {saving ? 'Saving…' : 'Save'}
            </button>
          </div>
        </form>
        <p className={`settings-status${status?.kind === 'error' ? ' is-error' : ''}`} role="status" aria-live="polite">
          {status?.text}
        </p>

        <section className="settings-section" aria-labelledby="s-model">
          <h3 id="s-model">Model</h3>
          {model ? (
            <dl className="kv">
              <div>
                <dt>Model</dt>
                <dd>
                  {model.name ? `${model.name} (${model.id})` : model.id}
                </dd>
              </div>
              {model.provider && (
                <div>
                  <dt>Provider</dt>
                  <dd>{model.provider}</dd>
                </div>
              )}
              {model.context_window && (
                <div>
                  <dt>Model context window</dt>
                  <dd>{model.context_window.toLocaleString()} tokens</dd>
                </div>
              )}
              {meta && (
                <div>
                  <dt>History sent per message</dt>
                  <dd>up to ~{meta.limits.context_token_budget.toLocaleString()} tokens (older messages are left out and marked)</dd>
                </div>
              )}
              {meta && (
                <div>
                  <dt>Longest reply</dt>
                  <dd>{meta.limits.max_completion_tokens.toLocaleString()} tokens, including reasoning</dd>
                </div>
              )}
              <div>
                <dt>Abilities</dt>
                <dd>Text only. No web access, files, images or tools.</dd>
              </div>
              {model.model_card && (
                <div>
                  <dt>Model card</dt>
                  <dd>
                    <a href={model.model_card} target="_blank" rel="noopener noreferrer">
                      Read the model card <IconExternal size={13} />
                    </a>
                  </dd>
                </div>
              )}
            </dl>
          ) : (
            <p className="settings-help">Model details appear once an assistant worker has connected.</p>
          )}
        </section>

        <section className="settings-section" aria-labelledby="s-shortcuts">
          <h3 id="s-shortcuts">Keyboard shortcuts</h3>
          <dl className="kv kv-compact">
            <div>
              <dt>New chat</dt>
              <dd>
                <kbd>{MOD}</kbd> <kbd>Shift</kbd> <kbd>O</kbd>
              </dd>
            </div>
            <div>
              <dt>Search conversations</dt>
              <dd>
                <kbd>{MOD}</kbd> <kbd>K</kbd>
              </dd>
            </div>
            <div>
              <dt>Stop generating</dt>
              <dd>
                <kbd>Esc</kbd> in the message box
              </dd>
            </div>
            <div>
              <dt>New line</dt>
              <dd>
                <kbd>Shift</kbd> <kbd>Enter</kbd>
              </dd>
            </div>
          </dl>
        </section>

        <section className="settings-section" aria-labelledby="s-data">
          <h3 id="s-data">Your data</h3>
          <p className="settings-help">
            {APP_NAME} has no passwords. This workspace is tied to an access key saved in this browser. Copy it to open the same conversations on another device, and keep it private: anyone with it can read them.
            {meta ? ` Conversations untouched for ${meta.limits.retention_days} days are deleted automatically.` : ''}
          </p>
          <div className="key-row">
            <code className="key-value" aria-label="Access key">
              {revealKey ? key : '•'.repeat(24)}
            </code>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRevealKey((v) => !v)}>
              {revealKey ? 'Hide' : 'Show'}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={async () => {
                if (await copyText(key)) {
                  setKeyCopied(true)
                  setTimeout(() => setKeyCopied(false), 1600)
                }
              }}
            >
              {keyCopied ? 'Copied' : 'Copy key'}
            </button>
          </div>
          <div className="danger-zone">
            <button type="button" className="btn btn-ghost btn-sm" onClick={onSignOut}>
              Sign out of this browser
            </button>
            <button type="button" className="btn btn-danger-ghost btn-sm" onClick={onDeleteWorkspace}>
              Delete workspace and all conversations
            </button>
          </div>
        </section>
      </div>
    </dialog>
  )
}
