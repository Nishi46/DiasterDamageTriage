import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as authApi from '../../api/auth'
import { hadSessionInThisTab, markHadSession } from '../../hooks/useSession'
import { ApiError } from '../../lib/api'
import { Route, renderWithDispatchProviders, stubConfigFetch } from '../../test/dispatchHarness'
import { RequireSession } from './RequireSession'

const UNAUTHENTICATED = new ApiError('Sign in to continue.', 401, { code: 'UNAUTHENTICATED' })

function renderGuarded(path = '/dispatch?types=flooding') {
  return renderWithDispatchProviders(
    <>
      <Route
        path="/dispatch"
        element={
          <RequireSession>
            <p>Map page</p>
          </RequireSession>
        }
      />
      <Route path="/dispatch/login" element={<p>Login page</p>} />
    </>,
    { path },
  )
}

beforeEach(() => {
  stubConfigFetch()
  sessionStorage.clear()
})

describe('RequireSession', () => {
  it('shows a loading line while checking', () => {
    vi.spyOn(authApi, 'me').mockReturnValue(new Promise(() => {}))
    renderGuarded()
    expect(screen.getByText('Checking your sign-in…')).toBeInTheDocument()
  })

  it('renders the page for a signed-in dispatcher and remembers the tab had a session', async () => {
    vi.spyOn(authApi, 'me').mockResolvedValue({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
    renderGuarded()

    expect(await screen.findByText('Map page')).toBeInTheDocument()
    expect(hadSessionInThisTab()).toBe(true)
  })

  it('sends a first visit to login with next and no reason, keeping the filter query', async () => {
    vi.spyOn(authApi, 'me').mockRejectedValue(UNAUTHENTICATED)
    renderGuarded()

    expect(await screen.findByText('Login page')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent(
      `/dispatch/login?next=${encodeURIComponent('/dispatch?types=flooding')}`,
    )
    expect(screen.getByTestId('location')).not.toHaveTextContent('reason')
  })

  it('adds reason=expired when this tab had a session', async () => {
    markHadSession()
    vi.spyOn(authApi, 'me').mockRejectedValue(UNAUTHENTICATED)
    renderGuarded('/dispatch')

    expect(await screen.findByText('Login page')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent('/dispatch/login?next=%2Fdispatch&reason=expired')
  })

  it('shows other errors with Retry', async () => {
    const user = userEvent.setup()
    const me = vi.spyOn(authApi, 'me').mockRejectedValueOnce(new ApiError('Something went wrong.', 0))
    renderGuarded()

    expect(await screen.findByText('Something went wrong.')).toBeInTheDocument()
    me.mockResolvedValue({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.getByText('Map page')).toBeInTheDocument())
  })
})
