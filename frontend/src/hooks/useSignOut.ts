import { useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { useNavigate } from 'react-router'
import { logout } from '../api/auth'
import { forgetSession } from './useSession'

// Shared by every dispatcher page's Sign out button.
export function useSignOut(): () => Promise<void> {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  return useCallback(async () => {
    try {
      await logout()
    } catch (error) {
      // Logging out never blocks leaving: the cookie expires on its own, and login replaces it.
      console.warn('Sign-out request failed; leaving anyway', error)
    }
    forgetSession()
    queryClient.clear()
    navigate('/dispatch/login', { replace: true })
  }, [navigate, queryClient])
}
