import type { Conversation } from '../api/types'
import { dateGroup, groupByDate } from './dates'
import { conversationToMarkdown, slugify } from './export'

describe('dateGroup', () => {
  const now = new Date(2026, 11, 3, 15, 0)
  it.each([
    [new Date(2026, 11, 3, 1, 0), 'Today'],
    [new Date(2026, 11, 2, 23, 0), 'Yesterday'],
    [new Date(2026, 10, 29), 'Previous 7 days'],
    [new Date(2026, 10, 10), 'Previous 30 days'],
    [new Date(2025, 0, 1), 'Older'],
  ])('%s -> %s', (date, group) => {
    expect(dateGroup(date.toISOString(), now)).toBe(group)
  })

  it('groups in a fixed order', () => {
    const items = [{ updated_at: new Date(2025, 0, 1).toISOString() }, { updated_at: now.toISOString() }]
    expect(groupByDate(items, now).map(([g]) => g)).toEqual(['Today', 'Older'])
  })
})

describe('export', () => {
  it('writes a readable Markdown transcript without empty or failed placeholders', () => {
    const conv: Conversation = {
      id: 'c', user_id: 'u', title: 'Trip plan', title_source: 'auto', created_at: '', updated_at: '',
      messages: [
        { id: '1', role: 'user', content: 'Plan a trip', created_at: '2026-12-03T10:00:00Z', status: 'complete' },
        { id: '2', role: 'assistant', content: 'Day 1…', created_at: '2026-12-03T10:00:05Z', status: 'cancelled' },
        { id: '3', role: 'assistant', content: '', created_at: '2026-12-03T10:01:00Z', status: 'error' },
      ],
    }
    const md = conversationToMarkdown(conv, 'Tessel', 'Ada')
    expect(md).toMatch(/^# Trip plan/)
    expect(md).toContain('### Ada')
    expect(md).toContain('### Tessel (stopped early)')
    expect(md.match(/### Tessel/g)).toHaveLength(1)
  })

  it('slugifies titles for file names', () => {
    expect(slugify('Why does “this” fail?')).toBe('why-does-this-fail')
    expect(slugify('???')).toBe('conversation')
  })
})
