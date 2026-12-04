import type { Meta } from '../api/types'
import { APP_NAME, LogoMark } from './Logo'

// Every starter is something a text-only model with no tools can do well.
const STARTERS = [
  { title: 'Explain a concept', prompt: 'Explain how public-key cryptography works, using a simple analogy first and then the technical version.' },
  { title: 'Tighten my writing', prompt: 'Rewrite this paragraph to be clearer and more concise:\n\n' },
  { title: 'Find a bug', prompt: 'Why does this Python code print the same number three times, and how do I fix it?\n\nfuncs = [lambda: i for i in range(3)]\nprint([f() for f in funcs])' },
  { title: 'Make a plan', prompt: 'Help me plan a focused 2-hour study session for learning SQL joins. Make it a short checklist.' },
]

function greeting(now = new Date()): string {
  const h = now.getHours()
  return h < 5 ? 'Working late' : h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

export function Welcome({ name }: { name: string }) {
  return (
    <section className="welcome" aria-labelledby="welcome-title">
      <LogoMark size={32} />
      <h1 id="welcome-title" className="welcome-title">
        {greeting()}, {name}
      </h1>
      <p className="welcome-lede">
        Ask {APP_NAME} to explain, write, reason or code. It works from what you type here and can’t browse the web, open links or read files.
      </p>
    </section>
  )
}

/** Example prompts. They fill the composer for editing; nothing is sent until the user sends it. */
export function Starters({ meta, onPick, placement }: { meta: Meta | null; onPick: (prompt: string) => void; placement: 'docked' | 'inline' }) {
  const model = meta?.model
  return (
    <div className={`starters starters-${placement}`}>
      <ul className="starter-list" aria-label="Example prompts">
        {STARTERS.map((s) => (
          <li key={s.title}>
            <button type="button" className="starter" onClick={() => onPick(s.prompt)}>
              <span className="starter-title">{s.title}</span>
              <span className="starter-text">{s.prompt.split('\n')[0]}</span>
            </button>
          </li>
        ))}
      </ul>
      {model && (
        <p className="welcome-model">
          {model.id === 'mock' ? (
            <>
              Connected to <strong>{model.name ?? model.id}</strong>: canned test replies, not a real model.
            </>
          ) : (
            <>
              Answers come from <strong>{model.name ?? model.id}</strong>
              {model.provider ? ` on ${model.provider === 'groq' ? 'Groq' : model.provider}` : ''}. It can make mistakes, so check anything important.
            </>
          )}
        </p>
      )}
    </div>
  )
}
