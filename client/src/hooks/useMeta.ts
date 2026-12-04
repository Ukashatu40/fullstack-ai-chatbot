import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { Meta } from '../api/types'

/** Model details and worker availability, refreshed every 30 s while the tab is visible. */
export function useMeta() {
  const [meta, setMeta] = useState<Meta | null>(null)

  useEffect(() => {
    let cancelled = false
    const load = () => {
      if (document.visibilityState !== 'visible') return
      api.meta().then((m) => !cancelled && setMeta(m)).catch(() => {})
    }
    load()
    const timer = setInterval(load, 30_000)
    document.addEventListener('visibilitychange', load)
    return () => {
      cancelled = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange', load)
    }
  }, [])

  return meta
}
