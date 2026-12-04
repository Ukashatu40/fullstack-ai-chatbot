import type { Conversation } from '../api/types'
import { formatDateTime } from './dates'

export function conversationToMarkdown(conv: Conversation, assistantName: string, userName: string): string {
  const lines = [`# ${conv.title}`, '', `_Exported ${formatDateTime(new Date().toISOString())}_`, '']
  for (const m of conv.messages) {
    if (m.role === 'assistant' && !m.content.trim()) continue
    const who = m.role === 'user' ? userName : assistantName
    const note = m.status === 'cancelled' ? ' (stopped early)' : m.status === 'error' || m.status === 'interrupted' ? ' (incomplete)' : ''
    lines.push(`### ${who}${note}`, `_${formatDateTime(m.created_at)}_`, '', m.content.trim(), '')
  }
  return lines.join('\n')
}

export function slugify(title: string): string {
  return (
    title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
      .slice(0, 60) || 'conversation'
  )
}

export function downloadText(filename: string, text: string, type = 'text/markdown'): void {
  const url = URL.createObjectURL(new Blob([text], { type: `${type};charset=utf-8` }))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
