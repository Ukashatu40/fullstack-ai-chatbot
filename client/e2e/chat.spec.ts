import { expect, test, type Page } from '@playwright/test'

async function startWorkspace(page: Page, name = 'Ada') {
  await page.goto('/')
  await page.getByLabel('What should we call you?').fill(name)
  await page.getByRole('button', { name: 'Start chatting' }).click()
  await expect(page.getByRole('heading', { name: /^(Good (morning|afternoon|evening)|Working late), / })).toBeVisible()
  // Wait until the mock worker has announced itself.
  await expect(page.getByText(/Connected to Mock model \(testing only\)/).filter({ visible: true })).toBeVisible({ timeout: 15_000 })
}

const composer = (page: Page) => page.getByLabel('Message', { exact: true })
const replies = (page: Page) => page.locator('.msg-assistant')

async function send(page: Page, text: string) {
  await composer(page).fill(text)
  await composer(page).press('Enter')
}

async function waitForReply(page: Page, index: number) {
  await expect(replies(page).nth(index).getByRole('button', { name: /Regenerate reply|Retry/ })).toBeVisible({ timeout: 15_000 })
}

test.describe.configure({ mode: 'serial' })

test('send, stream, persist and restore after reload', async ({ page }) => {
  await startWorkspace(page)
  await send(page, 'Remember the code word: heron')
  await expect(page).toHaveURL(/\/c\//)
  await waitForReply(page, 0)
  await expect(replies(page).nth(0)).toContainText('You said: Remember the code word: heron')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Remember the code word: heron')

  await send(page, 'What was it?')
  await waitForReply(page, 1)
  // The second turn saw the first exchange as context.
  await expect(replies(page).nth(1)).toContainText('I can see 2 earlier messages')

  const url = page.url()
  await page.reload()
  await expect(page).toHaveURL(url)
  await expect(replies(page)).toHaveCount(2)
  await expect(page.getByRole('navigation', { name: 'Conversations' }).getByRole('link', { name: /Remember the code word/ })).toBeVisible()
})

test('stop keeps the partial reply, and regenerate replaces it', async ({ page }) => {
  await startWorkspace(page)
  await send(page, '[mock:slow] tell me a long story')
  await expect(replies(page).nth(0)).toContainText('word3', { timeout: 10_000 })
  await page.getByRole('button', { name: 'Stop generating' }).click()
  await expect(page.getByText('Stopped. The partial reply is kept.')).toBeVisible({ timeout: 10_000 })
  const partial = await replies(page).nth(0).locator('.prose').innerText()
  expect(partial).not.toContain('word299')

  await page.reload()
  await expect(page.getByText('Stopped. The partial reply is kept.')).toBeVisible()

  await replies(page).nth(0).getByRole('button', { name: 'Regenerate reply' }).click()
  await expect(page.getByRole('button', { name: 'Stop generating' })).toBeEnabled()
  await expect(replies(page).nth(0)).toContainText('word2', { timeout: 10_000 })
  // Esc in the composer stops too.
  await composer(page).focus()
  await page.keyboard.press('Escape')
  await expect(replies(page).nth(0).locator('.msg-note')).toHaveText(/^Stopped\./, { timeout: 10_000 })
  await expect(page.getByRole('status').filter({ hasText: 'Reply stopped.' })).toBeAttached()
  await expect(replies(page)).toHaveCount(1)
})

test('a provider failure is shown honestly and can be retried', async ({ page }) => {
  await startWorkspace(page)
  await send(page, '[mock:error] hello')
  const reply = replies(page).nth(0)
  await expect(reply.getByRole('alert')).toContainText('temporarily unavailable', { timeout: 15_000 })
  await expect(reply.getByRole('button', { name: 'Retry' })).toBeVisible()
  await reply.getByRole('button', { name: 'Retry' }).click()
  await expect(reply.getByRole('alert')).toContainText('temporarily unavailable', { timeout: 15_000 })
  await expect(replies(page)).toHaveCount(1)
})

test('edit and resend replaces the later messages', async ({ page }) => {
  await startWorkspace(page)
  await send(page, 'first draft')
  await waitForReply(page, 0)
  await send(page, 'follow up')
  await waitForReply(page, 1)

  const firstUser = page.locator('.msg-user').first()
  await firstUser.hover()
  await firstUser.getByRole('button', { name: 'Edit message' }).click()
  await expect(page.getByText('Sending this edit replaces the 3 messages after it.')).toBeVisible()
  await page.getByRole('textbox', { name: 'Edit message' }).fill('second draft')
  await page.getByRole('button', { name: 'Send edit' }).click()
  await waitForReply(page, 0)
  await expect(replies(page)).toHaveCount(1)
  await expect(replies(page).nth(0)).toContainText('You said: second draft')
  await expect(page.locator('.msg-user').first()).toContainText('Edited')
})

test('rename, search and delete with confirmation', async ({ page }) => {
  await startWorkspace(page)
  await send(page, 'Plan a garden')
  await waitForReply(page, 0)
  const nav = page.getByRole('navigation', { name: 'Conversations' })

  await nav.getByRole('button', { name: 'Options for Plan a garden' }).click()
  await page.getByRole('button', { name: 'Rename' }).click()
  const title = nav.getByLabel('Conversation title')
  await title.fill('Vegetable beds')
  await title.press('Enter')
  await expect(nav.getByRole('link', { name: /Vegetable beds/ })).toBeVisible()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Vegetable beds')

  await nav.getByRole('searchbox').fill('garden')
  await expect(nav.getByRole('link', { name: /Vegetable beds/ })).toBeVisible()
  await nav.getByRole('searchbox').fill('zzzz-no-match')
  await expect(nav.getByText(/No conversations match/)).toBeVisible()
  await nav.getByRole('searchbox').fill('')

  await page.getByRole('button', { name: 'Delete conversation' }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete this conversation?' })
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(nav.getByRole('link', { name: /Vegetable beds/ })).toBeVisible()
  await page.getByRole('button', { name: 'Delete conversation' }).click()
  await dialog.getByRole('button', { name: 'Delete' }).click()
  await expect(page).toHaveURL(/\/$/)
  await expect(nav.getByRole('link', { name: /Vegetable beds/ })).toHaveCount(0)
})

test('another workspace cannot open my conversation', async ({ page, browser }) => {
  await startWorkspace(page)
  await send(page, 'private note')
  await waitForReply(page, 0)
  const url = page.url()

  const other = await browser.newContext()
  const stranger = await other.newPage()
  await startWorkspace(stranger, 'Mallory')
  await stranger.goto(url)
  await expect(stranger.getByRole('heading', { name: 'Conversation not found' })).toBeVisible()
  await expect(stranger.getByText('private note')).toHaveCount(0)
  await other.close()
})

test('mobile drawer opens and navigates @mobile', async ({ page }) => {
  await startWorkspace(page)
  await send(page, 'hello from a phone')
  await waitForReply(page, 0)
  await page.getByRole('button', { name: 'Open sidebar' }).click()
  const nav = page.getByRole('navigation', { name: 'Conversations' })
  await expect(nav).toBeInViewport()
  // Escape closes only the innermost layer: first the item menu, then the drawer.
  await nav.getByRole('button', { name: /^Options for hello from a phone/ }).click()
  await expect(nav.getByRole('button', { name: 'Rename' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(nav.getByRole('button', { name: 'Rename' })).toHaveCount(0)
  await expect(nav).toBeInViewport()
  await nav.getByRole('button', { name: 'New chat' }).click()
  await expect(page.getByRole('heading', { name: /^(Good (morning|afternoon|evening)|Working late), / })).toBeVisible()
  await expect(nav).not.toBeInViewport()
})
