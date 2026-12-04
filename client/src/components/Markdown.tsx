import { memo, useState, type ComponentProps, type ReactNode } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import rehypeHighlight from 'rehype-highlight'
import remarkGfm from 'remark-gfm'
import { copyText } from '../lib/clipboard'
import { IconCheck, IconCopy } from './Icons'

/*
 * Model output is untrusted. Safety here comes from:
 * - no raw HTML (react-markdown escapes it; rehype-raw is deliberately absent)
 * - react-markdown's URL filter, which drops javascript:, data: and similar schemes
 * - links open in a new tab with rel="noopener noreferrer nofollow"
 * - images are never loaded: a reply (or a prompt-injected document) could
 *   otherwise leak data to a third party through an image URL
 */

interface HastNode {
  type: string
  value?: string
  children?: HastNode[]
  properties?: { className?: unknown }
}

function hastText(node: HastNode | undefined): string {
  if (!node) return ''
  if (node.type === 'text') return node.value ?? ''
  return (node.children ?? []).map(hastText).join('')
}

function CodeBlock({ node, children }: { node?: HastNode; children?: ReactNode }) {
  const [copied, setCopied] = useState(false)
  const code = node?.children?.find((c) => c.type === 'element')
  const classes = code?.properties?.className
  const lang = (Array.isArray(classes) ? classes : [])
    .map(String)
    .find((c) => c.startsWith('language-'))
    ?.slice('language-'.length)
  const text = hastText(code).replace(/\n$/, '')

  async function copy() {
    if (await copyText(text)) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    }
  }

  return (
    <div className="code-block">
      <div className="code-head">
        <span className="code-lang">{lang ?? 'text'}</span>
        <button type="button" className="code-copy" onClick={copy} aria-label={copied ? 'Copied' : `Copy ${lang ?? ''} code`.replace('  ', ' ')}>
          {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
          <span aria-hidden="true">{copied ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      <pre>{children}</pre>
    </div>
  )
}

const components: Components = {
  pre: ({ node, children }) => <CodeBlock node={node as HastNode}>{children}</CodeBlock>,
  a: ({ href, children }) =>
    href ? (
      <a href={href} target="_blank" rel="noopener noreferrer nofollow ugc">
        {children}
      </a>
    ) : (
      <>{children}</>
    ),
  img: ({ src, alt }) => (
    <span className="md-image-placeholder">
      [image{alt ? `: ${alt}` : ''}
      {typeof src === 'string' && src ? (
        <>
          {' — '}
          <a href={src} target="_blank" rel="noopener noreferrer nofollow ugc">
            open link
          </a>
        </>
      ) : null}
      ]
    </span>
  ),
  table: ({ children }) => (
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Table">
      <table>{children}</table>
    </div>
  ),
}

const remarkPlugins: ComponentProps<typeof ReactMarkdown>['remarkPlugins'] = [remarkGfm]
const rehypePlugins: ComponentProps<typeof ReactMarkdown>['rehypePlugins'] = [[rehypeHighlight, { detect: false, ignoreMissing: true }]]

export const Markdown = memo(function Markdown({ text, streaming = false }: { text: string; streaming?: boolean }) {
  return (
    <div className={streaming ? 'prose is-streaming' : 'prose'}>
      <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={rehypePlugins} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  )
})
