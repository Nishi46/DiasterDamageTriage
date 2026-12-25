import { act, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as authApi from '../api/auth'
import { Route, renderWithDispatchProviders, stubConfigFetch } from '../test/dispatchHarness'
import { markHadSession, hadSessionInThisTab, sessionKey } from './useSession'
import { useSignOut } from './useSignOut'

function SignOutButton() {
  const signOut = useSignOut()
  return (
    <button type="button" onClick={() => void signOut()}>
      Sign out
    </button>
  )
}

function renderButton() {
  const result = renderWithDispatchProviders(
    <>
      <Route path="/dispatch/incident" element={<SignOutButton />} />
      <Route path="/dispatch/login" element={<p>Login page</p>} />
    </>,
    { path: '/dispatch/incident?id=a' },
  )
  result.client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  return result
}

beforeEach(() => {
  stubConfigFetch()
  sessionStorage.clear()
  markHadSession()
})

describe('useSignOut', () => {
  it('logs out, forgets the session, clears the cache and goes to login', async () => {
    const logout = vi.spyOn(authApi, 'logout').mockResolvedValue()
    const { client } = renderButton()

    await act(async () => screen.getByRole('button', { name: 'Sign out' }).click())

    expect(logout).toHaveBeenCalled()
    expect(await screen.findByText('Login page')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent('/dispatch/login')
    expect(client.getQueryData(sessionKey)).toBeUndefined()
    expect(hadSessionInThisTab()).toBe(false)
  })

  it('still leaves when the logout request fails', async () => {
    vi.spyOn(authApi, 'logout').mockRejectedValue(new Error('offline'))
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const { client } = renderButton()

    await act(async () => screen.getByRole('button', { name: 'Sign out' }).click())

    expect(await screen.findByText('Login page')).toBeInTheDocument()
    expect(client.getQueryData(sessionKey)).toBeUndefined()
    expect(hadSessionInThisTab()).toBe(false)
  })
})
