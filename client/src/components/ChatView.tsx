import { useEffect, useRef, useState } from 'react'
import type { Meta, User } from '../api/types'
import { useAutoScroll } from '../hooks/useAutoScroll'
import { useChat, type ChatCallbacks } from '../hooks/useChat'
import { Composer, type ComposerHandle } from './Composer'
import { IconAlert, IconArrowDown, IconClose, IconCompose, IconDownload, IconSidebar, IconTrash } from './Icons'
import { APP_NAME, LogoMark } from './Logo'
import { MessageList } from './MessageList'
import { Starters, Welcome } from './Welcome'

interface Props extends ChatCallbacks {
  conversationId: string | null
  user: User
  meta: Meta | null
  /** Show the header's sidebar button (the sidebar is collapsed, or this is the mobile layout). */
  showSidebarButton: boolean
  onToggleSidebar: () => void
  onNewChat: () => void
  onExport: (id: string) => void
  onDelete: (conv: { id: string; title: string }) => void
  renamedTitle: { id: string; title: string } | null
}

export function ChatView({ conversationId, user, meta, showSidebarButton, onToggleSidebar, onNewChat, onExport, onDelete, renamedTitle, onActivity, onCreated }: Props) {
  const { state, send, regenerate, edit, stop, dismissNotice, renamed } = useChat(conversationId, { onActivity, onCreated })
  const { conversation, generation, loading, loadError, notice } = state
  const composer = useRef<ComposerHandle>(null)
  const messages = conversation?.messages ?? []
  const lastContent = messages[messages.length - 1]?.content.length ?? 0
  const { ref: scrollRef, atBottom, onScroll, scrollToBottom } = useAutoScroll<HTMLDivElement>(`${messages.length}:${lastContent}:${generation?.phase}`, messages.length > 0)
  const [announcement, setAnnouncement] = useState('')
  const wasGenerating = useRef(false)

  // Keep the header in sync when the sidebar renames this conversation.
  useEffect(() => {
    if (renamedTitle && renamedTitle.id === conversation?.id) renamed(renamedTitle.title)
  }, [renamedTitle, conversation?.id, renamed])

  // Screen readers get short status updates instead of every streamed token.
  const last = messages[messages.length - 1]
  const lastStatus = last?.status
  const lastError = last?.error?.message
  const generating = generation !== null
  useEffect(() => {
    if (generating && !wasGenerating.current) setAnnouncement(`${APP_NAME} is replying…`)
    if (!generating && wasGenerating.current) {
      setAnnouncement(lastStatus === 'cancelled' ? 'Reply stopped.' : lastStatus === 'error' || lastStatus === 'interrupted' ? `Reply failed: ${lastError ?? ''}` : 'Reply finished.')
    }
    wasGenerating.current = generating
  }, [generating, lastStatus, lastError])

  useEffect(() => {
    if (!loading) composer.current?.focus()
  }, [conversationId, loading])

  // Sending is an explicit "show me the reply": always jump to the bottom.
  async function handleSend(text: string) {
    requestAnimationFrame(() => scrollToBottom())
    return send(text)
  }
  const pick = (prompt: string) => composer.current?.setText(prompt)

  const busy = generation !== null
  const offline = meta !== null && meta.workers_online === 0
  const maxChars = meta?.limits.max_message_chars ?? 8000
  const empty = !loading && !loadError && messages.length === 0
  const workers = meta?.workers_online ?? 0

  let body: React.ReactNode
  if (loading) {
    body = (
      <div className="chat-loading" role="status" aria-busy="true">
        <span className="visually-hidden">Loading conversation…</span>
        <div className="skeleton skeleton-user" />
        <div className="skeleton-reply">
          <div className="skeleton skeleton-avatar" />
          <div className="skeleton-lines">
            <div className="skeleton skeleton-line" />
            <div className="skeleton skeleton-line" />
            <div className="skeleton skeleton-line short" />
          </div>
        </div>
      </div>
    )
  } else if (loadError) {
    body = (
      <div className="chat-empty" role="alert">
        <LogoMark size={32} />
        <h1 className="chat-empty-title">{loadError.code === 'not_found' ? 'Conversation not found' : 'Couldn’t open this conversation'}</h1>
        <p className="muted">{loadError.code === 'not_found' ? 'It may have been deleted, or it belongs to another workspace.' : loadError.message}</p>
        <button type="button" className="btn btn-primary" onClick={onNewChat}>
          <IconCompose size={16} /> Start a new chat
        </button>
      </div>
    )
  } else if (messages.length === 0) {
    body = (
      <>
        <Welcome name={user.name} />
        <Starters meta={meta} onPick={pick} placement="inline" />
      </>
    )
  } else if (conversation) {
    body = <MessageList conversation={conversation} generation={generation} userName={user.name} maxChars={maxChars} onRegenerate={regenerate} onEdit={edit} />
  }

  return (
    <div className={`chat${empty ? ' is-empty' : ''}`}>
      <header className="chat-header">
        {showSidebarButton && (
          <button type="button" className="icon-btn" onClick={onToggleSidebar} aria-label="Open sidebar" title="Open sidebar">
            <IconSidebar />
          </button>
        )}
        {loading ? (
          <span className="skeleton skeleton-title" aria-hidden="true" />
        ) : conversation && messages.length > 0 ? (
          <h1 className="chat-title" title={conversation.title}>
            {conversation.title}
          </h1>
        ) : (
          <span className="chat-title" />
        )}
        <div className="chat-header-actions">
          {meta?.model && (
            <span className={`model-status${workers === 0 ? ' is-offline' : ''}`} title={workers === 0 ? 'No worker is running, so replies will fail' : `${meta.model.id} · ${workers} worker${workers === 1 ? '' : 's'} online`}>
              <span className="status-dot" aria-hidden="true" />
              {meta.model.name ?? meta.model.id}
              <span className="visually-hidden">{workers === 0 ? ', offline' : ', online'}</span>
            </span>
          )}
          {conversation && messages.length > 0 && (
            <>
              <button type="button" className="icon-btn" onClick={() => onExport(conversation.id)} aria-label="Export conversation as Markdown" title="Export as Markdown">
                <IconDownload />
              </button>
              <button type="button" className="icon-btn" onClick={() => onDelete({ id: conversation.id, title: conversation.title })} aria-label="Delete conversation" title="Delete conversation">
                <IconTrash />
              </button>
            </>
          )}
        </div>
      </header>

      <div className="chat-scroll" ref={scrollRef} onScroll={onScroll}>
        <div className="chat-column">{body}</div>
      </div>

      <div className="chat-footer">
        <div className="chat-column">
          {!atBottom && messages.length > 0 && (
            <button type="button" className="jump-btn" onClick={() => scrollToBottom('smooth')}>
              <IconArrowDown size={15} /> Jump to latest
            </button>
          )}
          {notice && (
            <div className="banner banner-error" role="alert">
              <IconAlert size={16} />
              <span>{notice.message}</span>
              <button type="button" className="icon-btn" onClick={dismissNotice} aria-label="Dismiss message">
                <IconClose size={15} />
              </button>
            </div>
          )}
          {offline && !notice && (
            <div className="banner banner-warn" role="status">
              <IconAlert size={16} />
              <span>The assistant is offline: no worker is running. Messages will fail until it’s back.</span>
            </div>
          )}
          {!loadError && (
            <Composer
              ref={composer}
              busy={busy}
              canStop={busy && generation?.id !== null && generation?.phase !== 'stopping'}
              disabled={loading}
              disabledReason="Loading…"
              placeholder={empty ? `Message ${APP_NAME}…` : 'Reply…'}
              maxChars={maxChars}
              onSend={handleSend}
              onStop={stop}
            />
          )}
          {empty && <Starters meta={meta} onPick={pick} placement="docked" />}
          {!empty && !loadError && <p className="disclaimer">{APP_NAME} can be wrong. Check important facts.</p>}
        </div>
      </div>
      <div className="visually-hidden" role="status" aria-live="polite">
        {announcement}
      </div>
    </div>
  )
}
