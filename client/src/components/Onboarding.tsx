import { useState, type FormEvent } from 'react'
import { ApiError, accessKey, api } from '../api/client'
import type { User } from '../api/types'
import { useMeta } from '../hooks/useMeta'
import { Wordmark } from './Logo'

interface Props {
  notice?: string
  onReady: (user: User) => void
}

export function Onboarding({ notice, onReady }: Props) {
  const [mode, setMode] = useState<'new' | 'key'>('new')
  const [name, setName] = useState('')
  const [key, setKey] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const meta = useMeta()
  const model = meta?.model

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    if (mode === 'new' && !name.trim()) return setError('Enter a name so the assistant knows what to call you.')
    if (mode === 'key' && !key.trim()) return setError('Paste the access key from your other device.')
    setPending(true)
    try {
      if (mode === 'new') {
        const { user, access_key } = await api.createSession(name.trim())
        accessKey.set(access_key)
        onReady(user)
      } else {
        accessKey.set(key.trim())
        onReady(await api.me())
      }
    } catch (err) {
      if (mode === 'key') accessKey.clear()
      setError(err instanceof ApiError && err.code === 'unauthenticated' ? 'That access key wasn’t recognised. Check that you copied all of it.' : (err as Error).message)
      setPending(false)
    }
  }

  return (
    <main className="onboarding">
      <div className="onboarding-card">
        <Wordmark />
        <h1 className="onboarding-title">A focused assistant for writing, reasoning and code.</h1>
        <p className="onboarding-lede">It works only from what you tell it, and it says so when it isn’t sure.</p>

        {notice && (
          <p className="notice" role="status">
            {notice}
          </p>
        )}

        <form onSubmit={submit} noValidate>
          {mode === 'new' ? (
            <>
              <label htmlFor="onboard-name" className="label">
                What should we call you?
              </label>
              <input
                id="onboard-name"
                className="input"
                autoComplete="given-name"
                maxLength={60}
                value={name}
                onChange={(e) => setName(e.target.value)}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? 'onboard-error' : 'onboard-facts'}
                autoFocus
              />
            </>
          ) : (
            <>
              <label htmlFor="onboard-key" className="label">
                Access key
              </label>
              <input
                id="onboard-key"
                className="input mono"
                autoComplete="off"
                spellCheck={false}
                value={key}
                onChange={(e) => setKey(e.target.value)}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? 'onboard-error' : 'onboard-key-help'}
                placeholder="tsl_…"
                autoFocus
              />
              <p id="onboard-key-help" className="field-help">
                Find it under Settings → Your data on the device you used before.
              </p>
            </>
          )}
          {error && (
            <p id="onboard-error" className="field-error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="btn btn-primary btn-block" disabled={pending}>
            {pending ? 'Opening…' : mode === 'new' ? 'Start chatting' : 'Open workspace'}
          </button>
        </form>
        <button
          type="button"
          className="link-btn"
          onClick={() => {
            setMode(mode === 'new' ? 'key' : 'new')
            setError(null)
          }}
        >
          {mode === 'new' ? 'I have an access key' : 'Start a new workspace instead'}
        </button>

        <ul id="onboard-facts" className="onboarding-facts">
          <li>
            <strong>No account or password.</strong> You get a private workspace and a key saved in this browser. Copy the key from Settings to open the workspace elsewhere.
          </li>
          {model && (
            <li>
              <strong>{model.id === 'mock' ? 'Test mode.' : `Runs ${model.name ?? model.id}.`}</strong>{' '}
              {model.id === 'mock' ? 'Replies are canned test output, not a real model.' : 'It reads text only and has no web access, so it can be out of date.'}
            </li>
          )}
          {meta && (
            <li>
              <strong>Kept for {meta.limits.retention_days} days.</strong> Conversations are deleted after {meta.limits.retention_days} days without activity, or sooner if you delete them.
            </li>
          )}
        </ul>
      </div>
    </main>
  )
}
