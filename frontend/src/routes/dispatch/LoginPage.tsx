import { useQueryClient } from '@tanstack/react-query'
import { CircleAlert, Eye, EyeOff } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { login } from '../../api/auth'
import { Button } from '../../components/ui/Button'
import { StatusLine } from '../../components/ui/StatusLine'
import { incidentKeys } from '../../hooks/useIncidentData'
import { markHadSession, sessionKey } from '../../hooks/useSession'
import { ApiError, DEFAULT_ERROR_MESSAGE } from '../../lib/api'
import { useAppConfig } from '../../lib/config/AppConfigProvider'
import styles from './LoginPage.module.css'

export const LOGIN_WAKING_MS = 5_000
const DISPLAY_NAME_MAX = 40
const DEFAULT_RETRY_AFTER_S = 60
const TICK_MS = 1_000

// Only paths inside the dispatcher screens; anything else (another site, //host, /report) goes to the map.
function safeNext(next: string | null): string {
  if (!next || !next.startsWith('/dispatch') || next.startsWith('/dispatch/login')) return '/dispatch'
  const rest = next.slice('/dispatch'.length)
  return rest === '' || rest.startsWith('/') || rest.startsWith('?') ? next : '/dispatch'
}

function waitWords(seconds: number): string {
  if (seconds >= 60) {
    const minutes = Math.ceil(seconds / 60)
    return minutes === 1 ? '1 minute' : `${minutes} minutes`
  }
  return seconds === 1 ? '1 second' : `${seconds} seconds`
}

function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

interface FieldErrors {
  name?: string
  password?: string
}

// Screen A of the live-map design.
export default function LoginPage() {
  const config = useAppConfig()
  const townName = config.status === 'ready' ? config.config.townName : null
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const nameId = useId()
  const nameHintId = useId()
  const nameErrorId = useId()
  const passwordId = useId()
  const passwordErrorId = useId()
  const passwordRef = useRef<HTMLInputElement>(null)
  const nameRef = useRef<HTMLInputElement>(null)

  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [errors, setErrors] = useState<FieldErrors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [slow, setSlow] = useState(false)
  // Rate limit: when it ends, the original wait (for the message), and the clock for the countdown.
  const [limitedUntil, setLimitedUntil] = useState<number | null>(null)
  const [limitWaitS, setLimitWaitS] = useState(0)
  const [now, setNow] = useState(() => Date.now())
  const [canRetryNotice, setCanRetryNotice] = useState(false)

  useEffect(() => {
    if (!pending) return
    const timer = setTimeout(() => setSlow(true), LOGIN_WAKING_MS)
    return () => clearTimeout(timer)
  }, [pending])

  useEffect(() => {
    if (limitedUntil === null) return
    const timer = setInterval(() => {
      const current = Date.now()
      setNow(current)
      if (current >= limitedUntil) {
        setLimitedUntil(null)
        setCanRetryNotice(true)
      }
    }, TICK_MS)
    return () => clearInterval(timer)
  }, [limitedUntil])

  const remainingS = limitedUntil === null ? 0 : Math.max(0, Math.ceil((limitedUntil - now) / 1000))
  const limited = limitedUntil !== null

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (pending || limited) return

    const trimmed = name.trim()
    const nextErrors: FieldErrors = {}
    if (!trimmed) nextErrors.name = 'Enter your name.'
    if (!password) nextErrors.password = 'Enter the password.'
    setErrors(nextErrors)
    setFormError(null)
    setCanRetryNotice(false)
    if (nextErrors.name) {
      nameRef.current?.focus()
      return
    }
    if (nextErrors.password) {
      passwordRef.current?.focus()
      return
    }

    setPending(true)
    try {
      const session = await login({ password, displayName: trimmed })
      queryClient.setQueryData(sessionKey, session)
      // Drop anything cached under the old (expired) session so the map refetches.
      queryClient.removeQueries({ queryKey: incidentKeys.all })
      markHadSession()
      navigate(safeNext(params.get('next')), { replace: true })
    } catch (error) {
      setPending(false)
      setSlow(false)
      if (error instanceof ApiError && error.status === 401) {
        setErrors({ password: "That password isn't right." })
        setPassword('')
        passwordRef.current?.focus()
      } else if (error instanceof ApiError && error.status === 429) {
        const waitS = error.retryAfterS ?? DEFAULT_RETRY_AFTER_S
        const start = Date.now()
        setNow(start)
        setLimitWaitS(waitS)
        setLimitedUntil(start + waitS * 1000)
      } else {
        setFormError(error instanceof Error && error.message ? error.message : DEFAULT_ERROR_MESSAGE)
      }
    }
  }

  let statusText: string | null = null
  if (limited) statusText = `Too many attempts. Try again in ${waitWords(limitWaitS)}.`
  else if (canRetryNotice) statusText = 'You can try again now.'
  else if (pending && slow) statusText = 'The demo server is waking up. This can take up to a minute.'

  return (
    <main className={styles.page}>
      <p className={styles.product}>{townName ? `Damage Triage · ${townName}` : 'Damage Triage'}</p>
      <h1 className={styles.title}>Dispatcher sign-in</h1>
      <p className={styles.intro}>For the demo dispatcher screen. All reports here are made up.</p>

      {params.get('reason') === 'expired' && (
        <StatusLine tone="neutral" className={styles.notice}>
          Your session ended. Sign in again to go back to the map.
        </StatusLine>
      )}

      <form className={styles.form} noValidate onSubmit={submit}>
        <div className={styles.field}>
          <label htmlFor={nameId} className={styles.label}>
            Your name
          </label>
          <input
            ref={nameRef}
            id={nameId}
            className={styles.input}
            type="text"
            autoComplete="name"
            maxLength={DISPLAY_NAME_MAX}
            value={name}
            aria-invalid={errors.name ? true : undefined}
            aria-describedby={[nameHintId, errors.name ? nameErrorId : null].filter(Boolean).join(' ')}
            onChange={(event) => setName(event.target.value)}
          />
          <p id={nameHintId} className={styles.hint}>
            Shown on work orders you approve.
          </p>
          {errors.name && (
            <p id={nameErrorId} className={styles.error}>
              <CircleAlert className={styles.errorIcon} aria-hidden="true" focusable="false" />
              {errors.name}
            </p>
          )}
        </div>

        <div className={styles.field}>
          <label htmlFor={passwordId} className={styles.label}>
            Password
          </label>
          <div className={styles.passwordRow}>
            <input
              ref={passwordRef}
              id={passwordId}
              className={styles.input}
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              value={password}
              aria-invalid={errors.password ? true : undefined}
              aria-describedby={errors.password ? passwordErrorId : undefined}
              onChange={(event) => setPassword(event.target.value)}
            />
            <Button
              variant="text"
              icon={showPassword ? EyeOff : Eye}
              className={styles.showButton}
              aria-controls={passwordId}
              onClick={() => setShowPassword((shown) => !shown)}
            >
              {showPassword ? 'Hide' : 'Show'}
            </Button>
          </div>
          {errors.password && (
            <p id={passwordErrorId} className={styles.error}>
              <CircleAlert className={styles.errorIcon} aria-hidden="true" focusable="false" />
              {errors.password}
            </p>
          )}
        </div>

        {formError && (
          <StatusLine tone="danger" className={styles.notice}>
            {formError}
          </StatusLine>
        )}

        <div role="status" aria-live="polite" className={styles.status}>
          {statusText && <p className={styles.statusText}>{statusText}</p>}
        </div>

        <Button type="submit" size="lg" fullWidth busy={pending} ariaDisabled={limited}>
          {pending ? 'Signing in…' : 'Sign in'}
          {limited && <span aria-hidden="true">{` (${clock(remainingS)})`}</span>}
        </Button>
      </form>

      <footer className={styles.footer}>
        {townName
          ? `Demo dispatcher screen · made-up reports · not operated by ${townName}`
          : 'Demo dispatcher screen · made-up reports'}
      </footer>
    </main>
  )
}
