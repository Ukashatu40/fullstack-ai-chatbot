import { forwardRef, useEffect, useImperativeHandle, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api } from '../api/client'
import type { ConversationSummary } from '../api/types'
import { groupByDate } from '../lib/dates'
import { IconClose, IconCompose, IconDownload, IconMore, IconPencil, IconSearch, IconSettings, IconSidebar, IconTrash } from './Icons'
import { Wordmark } from './Logo'

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
const NEW_CHAT_KEYS = isMac ? '⇧⌘O' : 'Ctrl+Shift+O'
const SEARCH_KEYS = isMac ? '⌘K' : 'Ctrl+K'

export interface SidebarHandle {
  focusSearch: () => void
}

interface Props {
  items: ConversationSummary[]
  loading: boolean
  error: string | null
  activeId: string | null
  userName: string
  /** Desktop: the sidebar collapses instead of closing like a drawer. */
  collapsible: boolean
  onSelect: (id: string) => void
  onNew: () => void
  onRename: (id: string, title: string) => Promise<void>
  onDelete: (conv: ConversationSummary) => void
  onExport: (id: string) => void
  onRetry: () => void
  onOpenSettings: () => void
  onClose: () => void
}

function ItemMenu({ conv, onRename, onDelete, onExport }: { conv: ConversationSummary; onRename: () => void; onDelete: () => void; onExport: () => void }) {
  const [open, setOpen] = useState(false)
  const wrap = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => !wrap.current?.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', onDoc)
    wrap.current?.querySelector<HTMLButtonElement>('.menu button')?.focus()
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) {
      e.preventDefault() // close only the menu, not the drawer behind it
      setOpen(false)
      trigger.current?.focus()
    }
  }

  const act = (fn: () => void) => () => {
    setOpen(false)
    fn()
  }

  return (
    <div className="item-menu" ref={wrap} onKeyDown={onKeyDown}>
      <button ref={trigger} type="button" className="icon-btn item-menu-trigger" aria-label={`Options for ${conv.title}`} aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <IconMore size={16} />
      </button>
      {open && (
        <ul className="menu">
          <li>
            <button type="button" onClick={act(onRename)}>
              <IconPencil size={15} /> Rename
            </button>
          </li>
          <li>
            <button type="button" onClick={act(onExport)}>
              <IconDownload size={15} /> Export as Markdown
            </button>
          </li>
          <li>
            <button type="button" className="menu-danger" onClick={act(onDelete)}>
              <IconTrash size={15} /> Delete
            </button>
          </li>
        </ul>
      )}
    </div>
  )
}

function RenameForm({ conv, onDone, onRename }: { conv: ConversationSummary; onDone: () => void; onRename: (title: string) => Promise<void> }) {
  const [title, setTitle] = useState(conv.title)
  const [error, setError] = useState<string | null>(null)
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => ref.current?.select(), [])

  async function submit(e: FormEvent) {
    e.preventDefault()
    const clean = title.trim()
    if (!clean || clean === conv.title) return onDone()
    try {
      await onRename(clean)
      onDone()
    } catch (err) {
      setError((err as Error).message)
    }
  }

  return (
    <form className="rename-form" onSubmit={submit}>
      <label htmlFor={`rename-${conv.id}`} className="visually-hidden">
        Conversation title
      </label>
      <input
        id={`rename-${conv.id}`}
        ref={ref}
        className="rename-input"
        value={title}
        maxLength={120}
        onChange={(e) => setTitle(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault()
            onDone()
          }
        }}
        onBlur={submit}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `rename-err-${conv.id}` : undefined}
      />
      {error && (
        <p id={`rename-err-${conv.id}`} className="field-error" role="alert">
          {error}
        </p>
      )}
    </form>
  )
}

export const Sidebar = forwardRef<SidebarHandle, Props>(function Sidebar(props, handle) {
  const { items, loading, error, activeId, userName, collapsible, onSelect, onNew, onRename, onDelete, onExport, onRetry, onOpenSettings, onClose } = props
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<ConversationSummary[] | null>(null)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)

  useImperativeHandle(handle, () => ({ focusSearch: () => searchRef.current?.focus() }))

  // Server-side search (titles and message text), debounced.
  useEffect(() => {
    const q = query.trim()
    if (!q) return
    let ignore = false
    const timer = setTimeout(() => {
      api
        .listConversations(q)
        .then((r) => {
          if (!ignore) {
            setResults(r)
            setSearchError(null)
          }
        })
        .catch((e) => !ignore && setSearchError((e as Error).message))
    }, 250)
    return () => {
      ignore = true
      clearTimeout(timer)
    }
  }, [query])

  const searching = query.trim().length > 0
  const shown = searching ? (results ?? []) : items

  function renderItem(conv: ConversationSummary) {
    const active = conv.id === activeId
    return (
      <li key={conv.id} className={`conv-item${active ? ' is-active' : ''}`}>
        {renaming === conv.id ? (
          <RenameForm conv={conv} onDone={() => setRenaming(null)} onRename={(t) => onRename(conv.id, t)} />
        ) : (
          <>
            <a
              href={`/c/${conv.id}`}
              className="conv-link"
              aria-current={active ? 'page' : undefined}
              onClick={(e) => {
                if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
                e.preventDefault()
                onSelect(conv.id)
              }}
            >
              <span className="conv-title">{conv.title}</span>
              {conv.snippet && <span className="conv-snippet">{conv.snippet}</span>}
            </a>
            <ItemMenu conv={conv} onRename={() => setRenaming(conv.id)} onDelete={() => onDelete(conv)} onExport={() => onExport(conv.id)} />
          </>
        )}
      </li>
    )
  }

  return (
    <nav className="sidebar-inner" aria-label="Conversations">
      <div className="sidebar-top">
        <Wordmark />
        <button type="button" className="icon-btn sidebar-close" aria-label={collapsible ? 'Collapse sidebar' : 'Close sidebar'} title={collapsible ? 'Collapse sidebar' : 'Close sidebar'} onClick={onClose}>
          {collapsible ? <IconSidebar /> : <IconClose />}
        </button>
      </div>

      <button type="button" className="new-chat" onClick={onNew}>
        <IconCompose size={17} />
        <span>New chat</span>
        <kbd className="shortcut" aria-hidden="true">
          {NEW_CHAT_KEYS}
        </kbd>
      </button>

      <form className="search" role="search" onSubmit={(e) => e.preventDefault()}>
        <IconSearch size={16} className="search-icon" />
        <label htmlFor="conv-search" className="visually-hidden">
          Search conversations
        </label>
        <input
          id="conv-search"
          ref={searchRef}
          type="search"
          className="search-input"
          placeholder="Search conversations"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            if (!e.target.value.trim()) setResults(null)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && query) {
              e.preventDefault() // first Escape clears the search; the next one closes the drawer
              setQuery('')
              setResults(null)
            }
          }}
          autoComplete="off"
        />
        <kbd className="shortcut search-kbd" aria-hidden="true">
          {SEARCH_KEYS}
        </kbd>
      </form>

      <div className="conv-scroll">
        {searching ? (
          <section aria-label="Search results">
            <p className="group-label" aria-live="polite">
              {results === null ? 'Searching…' : results.length > 0 ? `${results.length} result${results.length === 1 ? '' : 's'}` : ''}
            </p>
            {searchError && (
              <p className="sidebar-msg" role="alert">
                {searchError}
              </p>
            )}
            {results !== null && results.length === 0 && !searchError && <p className="sidebar-msg">No conversations match “{query.trim()}”. Search looks at titles and message text.</p>}
            <ul className="conv-list">{shown.map(renderItem)}</ul>
          </section>
        ) : loading ? (
          <p className="sidebar-msg" role="status">
            Loading conversations…
          </p>
        ) : error ? (
          <div className="sidebar-msg" role="alert">
            <p>Couldn’t load your conversations.</p>
            <button type="button" className="btn btn-ghost btn-sm" onClick={onRetry}>
              Try again
            </button>
          </div>
        ) : items.length === 0 ? (
          <p className="sidebar-msg">Your conversations will appear here.</p>
        ) : (
          groupByDate(items).map(([group, convs]) => (
            <section key={group} aria-labelledby={`group-${group}`}>
              <h2 id={`group-${group}`} className="group-label">
                {group}
              </h2>
              <ul className="conv-list">{convs.map(renderItem)}</ul>
            </section>
          ))
        )}
      </div>

      <div className="sidebar-foot">
        <span className="avatar" aria-hidden="true">
          {userName.trim().charAt(0).toUpperCase() || '?'}
        </span>
        <span className="foot-name" title={userName}>
          {userName}
        </span>
        <button type="button" className="icon-btn" onClick={onOpenSettings} aria-label="Settings" title="Settings">
          <IconSettings />
        </button>
      </div>
    </nav>
  )
})
