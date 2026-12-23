import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as authApi from '../../api/auth'
import { sessionKey } from '../../hooks/useSession'
import { ApiError } from '../../lib/api'
import { Route, renderWithDispatchProviders, stubConfigFetch } from '../../test/dispatchHarness'
import LoginPage, { LOGIN_WAKING_MS } from './LoginPage'

const SESSION = { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' }

function renderLogin(path = '/dispatch/login') {
  return renderWithDispatchProviders(
    <>
      <Route path="/dispatch/login" element={<LoginPage />} />
      <Route path="/dispatch" element={<p>Map page</p>} />
    </>,
    { path },
  )
}

async function fillAndSubmit(user: ReturnType<typeof userEvent.setup>, name = 'Sam', password = 'secret') {
  if (name) await user.type(screen.getByLabelText('Your name'), name)
  if (password) await user.type(screen.getByLabelText('Password'), password)
  await user.click(screen.getByRole('button', { name: /Sign in/ }))
}

beforeEach(() => {
  stubConfigFetch()
  sessionStorage.clear()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('LoginPage', () => {
  it('shows the default screen with the town and the demo footer', async () => {
    renderLogin()

    expect(screen.getByRole('heading', { name: 'Dispatcher sign-in' })).toBeInTheDocument()
    expect(await screen.findByText('Damage Triage · Pleasanton')).toBeInTheDocument()
    expect(screen.getByText('Demo dispatcher screen · made-up reports · not operated by Pleasanton')).toBeInTheDocument()
    expect(screen.getByLabelText('Your name')).toHaveAttribute('autocomplete', 'name')
    expect(screen.getByLabelText('Your name')).toHaveAttribute('maxlength', '40')
  })

  it('signs in, stores the session and goes to /dispatch', async () => {
    const user = userEvent.setup()
    const login = vi.spyOn(authApi, 'login').mockResolvedValue(SESSION)
    const { client } = renderLogin()

    await fillAndSubmit(user)

    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/dispatch$/))
    expect(login).toHaveBeenCalledWith({ password: 'secret', displayName: 'Sam' })
    expect(client.getQueryData(sessionKey)).toEqual(SESSION)
  })

  it('follows a same-site next, filters included', async () => {
    const user = userEvent.setup()
    vi.spyOn(authApi, 'login').mockResolvedValue(SESSION)
    renderLogin(`/dispatch/login?next=${encodeURIComponent('/dispatch?types=flooding')}`)

    await fillAndSubmit(user)

    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/dispatch?types=flooding'))
  })

  it.each(['//evil.example/dispatch', 'https://evil.example', '/report'])('ignores an off-site next: %s', async (next) => {
    const user = userEvent.setup()
    vi.spyOn(authApi, 'login').mockResolvedValue(SESSION)
    renderLogin(`/dispatch/login?next=${encodeURIComponent(next)}`)

    await fillAndSubmit(user)

    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/dispatch$/))
  })

  it('shows "Signing in…" with aria-busy while pending, then the waking line after 5 s', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    vi.spyOn(authApi, 'login').mockReturnValue(new Promise(() => {}))
    renderLogin()

    await fillAndSubmit(user)

    const button = screen.getByRole('button', { name: 'Signing in…' })
    expect(button).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByText(/waking up/)).not.toBeInTheDocument()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LOGIN_WAKING_MS)
    })
    expect(screen.getByText('The demo server is waking up. This can take up to a minute.')).toBeInTheDocument()
  })

  it('on a wrong password: inline error, name kept, password cleared and focused', async () => {
    const user = userEvent.setup()
    vi.spyOn(authApi, 'login').mockRejectedValue(
      new ApiError("That password isn't right.", 401, { code: 'INVALID_PASSWORD' }),
    )
    renderLogin()

    await fillAndSubmit(user)

    const password = await screen.findByLabelText('Password')
    await waitFor(() => expect(password).toHaveAttribute('aria-invalid', 'true'))
    expect(password).toHaveValue('')
    expect(password).toHaveFocus()
    expect(password).toHaveAccessibleDescription("That password isn't right.")
    expect(screen.getByLabelText('Your name')).toHaveValue('Sam')
  })

  it('on 429: disables the button with a countdown, then says you can try again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const login = vi
      .spyOn(authApi, 'login')
      .mockRejectedValue(new ApiError('Too many attempts.', 429, { code: 'RATE_LIMITED', retryAfterS: 60 }))
    renderLogin()

    await fillAndSubmit(user)

    expect(await screen.findByText('Too many attempts. Try again in 1 minute.')).toBeInTheDocument()
    const button = screen.getByRole('button', { name: /Sign in/ })
    expect(button).toHaveAttribute('aria-disabled', 'true')
    expect(button).toHaveTextContent('1:00')

    await user.click(button)
    expect(login).toHaveBeenCalledTimes(1)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000)
    })
    expect(button).toHaveTextContent('0:45')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(45_000)
    })
    expect(screen.getByRole('status')).toHaveTextContent('You can try again now.')
    expect(button).not.toHaveAttribute('aria-disabled')
  })

  it('shows the neutral line when the session expired', () => {
    renderLogin('/dispatch/login?reason=expired')
    expect(screen.getByText('Your session ended. Sign in again to go back to the map.')).toBeInTheDocument()
  })

  it('asks for a name and a password before sending', async () => {
    const user = userEvent.setup()
    const login = vi.spyOn(authApi, 'login')
    renderLogin()

    await user.type(screen.getByLabelText('Your name'), '   ')
    await user.click(screen.getByRole('button', { name: /Sign in/ }))

    expect(screen.getByLabelText('Your name')).toHaveAccessibleDescription(/Enter your name\./)
    expect(screen.getByLabelText('Password')).toHaveAccessibleDescription('Enter the password.')
    expect(login).not.toHaveBeenCalled()
  })

  it('shows and hides the password', async () => {
    const user = userEvent.setup()
    renderLogin()
    const password = screen.getByLabelText('Password')

    expect(password).toHaveAttribute('type', 'password')
    await user.click(screen.getByRole('button', { name: 'Show' }))
    expect(password).toHaveAttribute('type', 'text')
    await user.click(screen.getByRole('button', { name: 'Hide' }))
    expect(password).toHaveAttribute('type', 'password')
  })

  it('shows other errors with the server message', async () => {
    const user = userEvent.setup()
    vi.spyOn(authApi, 'login').mockRejectedValue(
      new ApiError('Dispatcher login is turned off.', 503, { code: 'LOGIN_DISABLED' }),
    )
    renderLogin()

    await fillAndSubmit(user)

    expect(await screen.findByText('Dispatcher login is turned off.')).toBeInTheDocument()
  })
})
