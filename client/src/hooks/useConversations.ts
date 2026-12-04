import { useCallback, useEffect, useState } from 'react'
import { api } from '../api/client'
import type { ConversationSummary } from '../api/types'

export function useConversations(enabled: boolean) {
  const [items, setItems] = useState<ConversationSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      setItems(await api.listConversations())
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!enabled) return
    let ignore = false
    api
      .listConversations()
      .then((list) => {
        if (ignore) return
        setItems(list)
        setError(null)
      })
      .catch((e) => !ignore && setError((e as Error).message))
      .finally(() => !ignore && setLoading(false))
    return () => {
      ignore = true
    }
  }, [enabled])

  /** Move a conversation to the top (or add it) after activity in it. */
  const touch = useCallback((summary: { id: string; title: string; updated_at: string }) => {
    setItems((prev) => {
      const existing = prev.find((c) => c.id === summary.id)
      const merged: ConversationSummary = existing
        ? { ...existing, ...summary }
        : { ...summary, created_at: summary.updated_at, message_count: 0 }
      return [merged, ...prev.filter((c) => c.id !== summary.id)]
    })
  }, [])

  const rename = useCallback((id: string, title: string) => {
    setItems((prev) => prev.map((c) => (c.id === id ? { ...c, title } : c)))
  }, [])

  const remove = useCallback((id: string) => {
    setItems((prev) => prev.filter((c) => c.id !== id))
  }, [])

  return { items, loading, error, refresh, touch, rename, remove }
}
