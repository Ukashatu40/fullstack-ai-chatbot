/**
 * Incremental parser for text/event-stream. EventSource can't send POST bodies
 * or Authorization headers, so streams are read from fetch() instead.
 */

export interface SSEFrame {
  event: string
  data: string
  id: string | null
}

export class SSEParser {
  private buffer = ''

  /** Feed a decoded chunk; returns every complete frame it finished. */
  push(chunk: string): SSEFrame[] {
    this.buffer += chunk.replace(/\r\n?/g, '\n')
    const frames: SSEFrame[] = []
    let boundary: number
    while ((boundary = this.buffer.indexOf('\n\n')) >= 0) {
      const block = this.buffer.slice(0, boundary)
      this.buffer = this.buffer.slice(boundary + 2)
      const frame = parseBlock(block)
      if (frame) frames.push(frame)
    }
    return frames
  }
}

function parseBlock(block: string): SSEFrame | null {
  let event = 'message'
  let id: string | null = null
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue // comment / keepalive
    const colon = line.indexOf(':')
    const field = colon < 0 ? line : line.slice(0, colon)
    let value = colon < 0 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
    else if (field === 'id') id = value
  }
  if (data.length === 0) return null
  return { event, data: data.join('\n'), id }
}
