import { useCallback, useEffect, useRef, useState } from 'react'

const NEAR_BOTTOM_PX = 96

/**
 * Follow new content only while the reader is at the bottom; once they scroll
 * up to read, leave them there and offer "Jump to latest" instead.
 *
 * Growth is watched with a ResizeObserver, so anything that makes the
 * conversation taller (streamed text, an error box, an opened details panel)
 * keeps a reader who is at the bottom at the bottom.
 */
export function useAutoScroll<T extends HTMLElement>(dependency: unknown, enabled = true) {
  const ref = useRef<T | null>(null)
  const [atBottom, setAtBottom] = useState(true)
  const atBottomRef = useRef(true)
  const programmatic = useRef(false)

  const onScroll = useCallback(() => {
    const el = ref.current
    if (!el) return
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM_PX
    // Intermediate positions of our own smooth scroll are not the reader leaving.
    if (programmatic.current && !near) return
    if (near) programmatic.current = false
    atBottomRef.current = near
    setAtBottom(near)
  }, [])

  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'auto') => {
    const el = ref.current
    if (!el) return
    programmatic.current = behavior === 'smooth'
    el.scrollTo({ top: el.scrollHeight, behavior })
    atBottomRef.current = true
    setAtBottom(true)
  }, [])

  // Only follow a conversation; the welcome screen should open at the top.
  useEffect(() => {
    if (enabled && atBottomRef.current) scrollToBottom()
  }, [dependency, enabled, scrollToBottom])

  useEffect(() => {
    const el = ref.current
    const content = el?.firstElementChild
    if (!enabled || !el || !content || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => {
      if (atBottomRef.current) el.scrollTop = el.scrollHeight
    })
    observer.observe(content)
    return () => observer.disconnect()
  }, [enabled])

  return { ref, atBottom, onScroll, scrollToBottom }
}
