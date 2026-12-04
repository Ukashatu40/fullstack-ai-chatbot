import { SSEParser } from './sse'

describe('SSEParser', () => {
  it('parses complete frames with event, id and data', () => {
    const frames = new SSEParser().push('id: 1-0\nevent: delta\ndata: {"text":"Hi"}\n\n')
    expect(frames).toEqual([{ id: '1-0', event: 'delta', data: '{"text":"Hi"}' }])
  })

  it('buffers frames split across chunks', () => {
    const parser = new SSEParser()
    expect(parser.push('event: delta\nda')).toEqual([])
    expect(parser.push('ta: {"text":"a"}\n')).toEqual([])
    expect(parser.push('\nevent: done\ndata: {}\n\n')).toEqual([
      { id: null, event: 'delta', data: '{"text":"a"}' },
      { id: null, event: 'done', data: '{}' },
    ])
  })

  it('ignores keepalive comments and handles CRLF', () => {
    const frames = new SSEParser().push(': keepalive\r\n\r\nevent: final\r\ndata: {"ok":true}\r\n\r\n')
    expect(frames).toEqual([{ id: null, event: 'final', data: '{"ok":true}' }])
  })

  it('joins multi-line data', () => {
    expect(new SSEParser().push('data: a\ndata: b\n\n')[0]?.data).toBe('a\nb')
  })
})
