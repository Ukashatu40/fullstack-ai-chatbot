import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Composer } from './Composer'

function setup(props: Partial<React.ComponentProps<typeof Composer>> = {}) {
  const onSend = vi.fn().mockResolvedValue(true)
  const onStop = vi.fn()
  render(<Composer busy={false} canStop={false} disabled={false} maxChars={20} onSend={onSend} onStop={onStop} {...props} />)
  return { onSend: (props.onSend as typeof onSend) ?? onSend, onStop, input: screen.getByLabelText('Message') }
}

describe('Composer', () => {
  it('sends trimmed text with Enter and clears the box', async () => {
    const { onSend, input } = setup()
    await userEvent.type(input, '  hello  {Enter}')
    expect(onSend).toHaveBeenCalledWith('hello')
    expect(input).toHaveValue('')
  })

  it('adds a new line with Shift+Enter', async () => {
    const { onSend, input } = setup()
    await userEvent.type(input, 'a{Shift>}{Enter}{/Shift}b')
    expect(onSend).not.toHaveBeenCalled()
    expect(input).toHaveValue('a\nb')
  })

  it('disables sending when empty or over the limit', async () => {
    const { onSend, input } = setup()
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
    await userEvent.type(input, 'x'.repeat(25))
    expect(screen.getByText('5 characters over the 20 limit')).toBeInTheDocument()
    expect(input).toHaveAttribute('aria-invalid', 'true')
    await userEvent.keyboard('{Enter}')
    expect(onSend).not.toHaveBeenCalled()
  })

  it('gives the text back if the server refuses it', async () => {
    const onSend = vi.fn().mockResolvedValue(false)
    const { input } = setup({ onSend })
    await userEvent.type(input, 'keep me{Enter}')
    expect(await screen.findByDisplayValue('keep me')).toBe(input)
  })

  it('shows Stop while busy and stops with Escape', async () => {
    const { onStop, input } = setup({ busy: true, canStop: true })
    expect(screen.queryByRole('button', { name: 'Send message' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Stop generating' }))
    input.focus()
    await userEvent.keyboard('{Escape}')
    expect(onStop).toHaveBeenCalledTimes(2)
  })

  it('cannot stop before the server has accepted the request', () => {
    setup({ busy: true, canStop: false })
    expect(screen.getByRole('button', { name: 'Stop generating' })).toBeDisabled()
  })
})
