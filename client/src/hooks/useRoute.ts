import { useCallback, useEffect, useState } from 'react'

/** Two routes: `/` (new chat) and `/c/:id`. Small enough not to need a router library. */
function parse(path: string): string | null {
  const match = /^\/c\/([A-Za-z0-9-]{1,64})\/?$/.exec(path)
  return match ? match[1]! : null
}

export function useRoute() {
  const [conversationId, setConversationId] = useState(() => parse(window.location.pathname))

  useEffect(() => {
    const onPop = () => setConversationId(parse(window.location.pathname))
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  const navigate = useCallback((id: string | null, { replace = false } = {}) => {
    const path = id ? `/c/${id}` : '/'
    if (window.location.pathname !== path) {
      window.history[replace ? 'replaceState' : 'pushState'](null, '', path)
    }
    setConversationId(id)
  }, [])

  return { conversationId, navigate }
}
