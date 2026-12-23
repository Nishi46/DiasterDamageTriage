import { getJson, postJson } from '../lib/api'
import type { DispatcherSession } from '../types/incident'

export interface LoginRequest {
  password: string
  displayName: string
}

// Sets the HttpOnly `dispatch_session` cookie on success.
export function login(request: LoginRequest, signal?: AbortSignal): Promise<DispatcherSession> {
  return postJson<DispatcherSession>('/api/v1/auth/login', request, { signal })
}

// 204 with no body; works without a session.
export async function logout(): Promise<void> {
  await postJson<unknown>('/api/v1/auth/logout', {})
}

// 401 UNAUTHENTICATED when the cookie is missing, invalid or expired.
export function me(signal?: AbortSignal): Promise<DispatcherSession> {
  return getJson<DispatcherSession>('/api/v1/auth/me', { signal })
}
