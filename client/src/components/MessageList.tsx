import type { Conversation } from '../api/types'
import type { Generation } from '../hooks/chatReducer'
import { APP_NAME } from './Logo'
import { MessageItem } from './MessageItem'

interface Props {
  conversation: Conversation
  generation: Generation | null
  userName: string
  maxChars: number
  onRegenerate: () => void
  onEdit: (id: string, text: string) => void
}

export function MessageList({ conversation, generation, userName, maxChars, onRegenerate, onEdit }: Props) {
  const messages = conversation.messages
  const busy = generation !== null
  const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant')
  // Show where the model's view of the conversation began for the latest reply.
  const boundaryId = lastAssistant?.context && lastAssistant.context.omitted_messages > 0 ? lastAssistant.context.first_message_id : null

  return (
    <ol className="message-list" aria-label="Messages">
      {messages.map((message, index) => (
        <MessageRow key={message.id} showBoundary={message.id === boundaryId} omitted={lastAssistant?.context?.omitted_messages ?? 0}>
          <MessageItem
            message={message}
            userName={userName}
            phase={generation?.messageId === message.id ? generation.phase : null}
            phaseStartedAt={generation?.messageId === message.id ? generation.startedAt : null}
            canRegenerate={!busy && message === lastAssistant && index === messages.length - 1}
            canEdit={!busy && message.role === 'user'}
            laterMessages={messages.length - index - 1}
            onRegenerate={onRegenerate}
            onEdit={onEdit}
            maxChars={maxChars}
          />
        </MessageRow>
      ))}
    </ol>
  )
}

function MessageRow({ showBoundary, omitted, children }: { showBoundary: boolean; omitted: number; children: React.ReactNode }) {
  if (!showBoundary) return <>{children}</>
  return (
    <>
      <li className="context-boundary">
        <span>
          {omitted} earlier message{omitted === 1 ? ' is' : 's are'} outside what {APP_NAME} could see for its latest reply
        </span>
      </li>
      {children}
    </>
  )
}
