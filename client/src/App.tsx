import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, accessKey, api } from './api/client'
import type { ConversationSummary, User } from './api/types'
import { ChatView } from './components/ChatView'
import { ConfirmDialog } from './components/ConfirmDialog'
import { APP_NAME, LogoMark } from './components/Logo'
import { Onboarding } from './components/Onboarding'
import { SettingsDialog } from './components/SettingsDialog'
import { Sidebar, type SidebarHandle } from './components/Sidebar'
import { useConversations } from './hooks/useConversations'
import { useMeta } from './hooks/useMeta'
import { useRoute } from './hooks/useRoute'
import { useTheme } from './hooks/useTheme'
import { conversationToMarkdown, downloadText, slugify } from './lib/export'

type Boot = { phase: 'loading' } | { phase: 'error'; message: string } | { phase: 'onboarding'; notice?: string } | { phase: 'ready'; user: User }

const DESKTOP = '(min-width: 900px)'

function useBoot() {
  const [boot, setBoot] = useState<Boot>(() => (accessKey.get() ? { phase: 'loading' } : { phase: 'onboarding' }))
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (boot.phase !== 'loading') return
    let ignore = false
    api
      .me()
      .then((user) => !ignore && setBoot({ phase: 'ready', user }))
      .catch((e) => {
        if (ignore) return
        if (e instanceof ApiError && e.status === 401) {
          accessKey.clear()
          setBoot({ phase: 'onboarding', notice: 'Your saved workspace could not be found. It may have been deleted. Start a new one below.' })
        } else setBoot({ phase: 'error', message: (e as Error).message })
      })
    return () => {
      ignore = true
    }
  }, [boot.phase, attempt])

  return { boot, setBoot, retry: () => (setBoot({ phase: 'loading' }), setAttempt((n) => n + 1)) }
}

export default function App() {
  const { boot, setBoot, retry } = useBoot()
  const theme = useTheme()

  if (boot.phase === 'loading' || boot.phase === 'error') {
    return (
      <main className="boot-screen">
        <LogoMark size={32} />
        {boot.phase === 'loading' ? (
          <p className="muted" role="status">
            Opening {APP_NAME}…
          </p>
        ) : (
          <div role="alert" className="boot-error">
            <p>{boot.message}</p>
            <button type="button" className="btn btn-primary" onClick={retry}>
              Try again
            </button>
          </div>
        )}
      </main>
    )
  }
  if (boot.phase === 'onboarding') {
    return <Onboarding notice={boot.notice} onReady={(user) => setBoot({ phase: 'ready', user })} />
  }
  return (
    <Workspace
      user={boot.user}
      theme={theme}
      onUserChange={(user) => setBoot({ phase: 'ready', user })}
      onSignedOut={(notice) => setBoot({ phase: 'onboarding', notice })}
    />
  )
}

interface WorkspaceProps {
  user: User
  theme: ReturnType<typeof useTheme>
  onUserChange: (u: User) => void
  onSignedOut: (notice?: string) => void
}

function Workspace({ user, theme, onUserChange, onSignedOut }: WorkspaceProps) {
  const { conversationId, navigate } = useRoute()
  const conversations = useConversations(true)
  const meta = useMeta()
  const sidebar = useRef<SidebarHandle>(null)
  const [isDesktop, setIsDesktop] = useState(() => window.matchMedia(DESKTOP).matches)
  const [desktopOpen, setDesktopOpen] = useState(true)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [pendingDelete, setPendingDelete] = useState<{ id: string; title: string } | null>(null)
  const [deleteWorkspace, setDeleteWorkspace] = useState(false)
  const [renamedTitle, setRenamedTitle] = useState<{ id: string; title: string } | null>(null)
  const [chatKey, setChatKey] = useState(0)
  const [toast, setToast] = useState<string | null>(null)

  useEffect(() => {
    if (!toast) return
    const timer = setTimeout(() => setToast(null), 3500)
    return () => clearTimeout(timer)
  }, [toast])

  useEffect(() => {
    const media = window.matchMedia(DESKTOP)
    const onChange = () => setIsDesktop(media.matches)
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])

  const sidebarVisible = isDesktop ? desktopOpen : drawerOpen

  const newChat = useCallback(() => {
    navigate(null)
    setChatKey((k) => k + 1) // fresh composer and state even if already on "/"
    setDrawerOpen(false)
  }, [navigate])

  // Global shortcuts: ⌘/Ctrl+K search, ⌘/Ctrl+Shift+O new chat.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const mod = e.metaKey || e.ctrlKey
      if (mod && !e.shiftKey && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (isDesktop) setDesktopOpen(true)
        else setDrawerOpen(true)
        requestAnimationFrame(() => sidebar.current?.focusSearch())
      } else if (mod && e.shiftKey && e.key.toLowerCase() === 'o') {
        e.preventDefault()
        newChat()
      } else if (e.key === 'Escape' && drawerOpen && !e.defaultPrevented && !document.querySelector('dialog[open]')) {
        // Inner layers (menus, rename, search, dialogs) handle Escape first.
        setDrawerOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isDesktop, drawerOpen, newChat])

  async function exportConversation(id: string) {
    try {
      const conv = await api.getConversation(id)
      downloadText(`${slugify(conv.title)}.md`, conversationToMarkdown(conv, APP_NAME, user.name))
      setToast('Conversation exported as Markdown.')
    } catch (e) {
      setToast(`Export failed: ${(e as Error).message}`)
    }
  }

  async function renameConversation(id: string, title: string) {
    const result = await api.renameConversation(id, title)
    conversations.rename(id, result.title)
    setRenamedTitle({ id, title: result.title })
  }

  async function confirmDelete() {
    if (!pendingDelete) return
    await api.deleteConversation(pendingDelete.id)
    conversations.remove(pendingDelete.id)
    if (pendingDelete.id === conversationId) newChat()
    setToast('Conversation deleted.')
  }

  async function confirmDeleteWorkspace() {
    await api.deleteMe()
    accessKey.clear()
    onSignedOut('Your workspace and all of its conversations were deleted.')
  }

  return (
    <div className={`app${sidebarVisible ? ' sidebar-open' : ' sidebar-closed'}`}>
      <a className="skip-link" href="#composer-input">
        Skip to message box
      </a>
      <aside className="sidebar" aria-hidden={!sidebarVisible || undefined} inert={!sidebarVisible || undefined}>
        <Sidebar
          ref={sidebar}
          items={conversations.items}
          loading={conversations.loading}
          error={conversations.error}
          activeId={conversationId}
          userName={user.name}
          collapsible={isDesktop}
          onSelect={(id) => {
            navigate(id)
            setDrawerOpen(false)
          }}
          onNew={newChat}
          onRename={renameConversation}
          onDelete={(c: ConversationSummary) => setPendingDelete({ id: c.id, title: c.title })}
          onExport={exportConversation}
          onRetry={conversations.refresh}
          onOpenSettings={() => {
            setSettingsOpen(true)
            setDrawerOpen(false)
          }}
          onClose={() => (isDesktop ? setDesktopOpen(false) : setDrawerOpen(false))}
        />
      </aside>
      {!isDesktop && drawerOpen && <button type="button" className="scrim" aria-label="Close sidebar" onClick={() => setDrawerOpen(false)} />}

      <main className="main" inert={(!isDesktop && drawerOpen) || undefined}>
        <ChatView
          key={chatKey}
          conversationId={conversationId}
          user={user}
          meta={meta}
          renamedTitle={renamedTitle}
          showSidebarButton={!sidebarVisible || !isDesktop}
          onToggleSidebar={() => (isDesktop ? setDesktopOpen((v) => !v) : setDrawerOpen(true))}
          onNewChat={newChat}
          onExport={exportConversation}
          onDelete={setPendingDelete}
          onActivity={conversations.touch}
          onCreated={(id) => navigate(id, { replace: true })}
        />
      </main>

      <SettingsDialog
        open={settingsOpen}
        user={user}
        meta={meta}
        theme={theme.preference}
        onTheme={theme.setPreference}
        onUserChange={onUserChange}
        onDeleteWorkspace={() => setDeleteWorkspace(true)}
        onSignOut={() => {
          accessKey.clear()
          onSignedOut('Signed out. Use your access key to open the workspace again.')
        }}
        onClose={() => setSettingsOpen(false)}
      />
      <ConfirmDialog
        open={pendingDelete !== null}
        title="Delete this conversation?"
        body={
          <p>
            “{pendingDelete?.title}” and all of its messages will be permanently deleted. This can’t be undone.
          </p>
        }
        confirmLabel="Delete"
        danger
        onConfirm={confirmDelete}
        onClose={() => setPendingDelete(null)}
      />
      <ConfirmDialog
        open={deleteWorkspace}
        title="Delete your workspace?"
        body={<p>Every conversation, your preferences and your access key will be permanently deleted. This can’t be undone.</p>}
        confirmLabel="Delete everything"
        danger
        onConfirm={confirmDeleteWorkspace}
        onClose={() => setDeleteWorkspace(false)}
      />
      <div role="status" aria-live="polite" className={toast ? 'toast' : 'visually-hidden'}>
        {toast}
      </div>
    </div>
  )
}
