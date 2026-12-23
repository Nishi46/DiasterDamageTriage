import { useEffect, useState } from 'react'
import { ApiError, DEFAULT_ERROR_MESSAGE, getJson } from '../lib/api'
import type { HealthResponse } from '../types/health'
import styles from './HealthPage.module.css'

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'success'; health: Partial<HealthResponse> }

const QUEUE_LABELS = [
  ['pending', 'Pending'],
  ['processing', 'Processing'],
  ['done', 'Done'],
  ['failed', 'Failed'],
] as const

function isHealthBody(body: unknown): body is Partial<HealthResponse> {
  return typeof body === 'object' && body !== null && 'status' in body
}

export default function HealthPage() {
  const [state, setState] = useState<State>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    getJson<Partial<HealthResponse>>('/api/v1/health')
      .then((health) => {
        if (!cancelled) setState({ kind: 'success', health: health ?? {} })
      })
      .catch((err: unknown) => {
        if (cancelled) return
        // A 503 still carries the health result, with the failing part named.
        if (err instanceof ApiError && err.status === 503 && isHealthBody(err.body)) {
          setState({ kind: 'success', health: err.body })
          return
        }
        setState({ kind: 'error', message: err instanceof ApiError ? err.message : DEFAULT_ERROR_MESSAGE })
      })
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <main className={styles.page}>
      <h1 className={styles.title}>System health</h1>
      {state.kind === 'loading' && (
        <p role="status" className={styles.muted}>
          Checking the backend…
        </p>
      )}
      {state.kind === 'error' && (
        <p role="alert" className={styles.error}>
          {state.message}
        </p>
      )}
      {state.kind === 'success' && <HealthDetails health={state.health} />}
    </main>
  )
}

function HealthDetails({ health }: { health: Partial<HealthResponse> }) {
  const status = health.status ?? 'unknown'
  const extensions = Object.entries(health.extensions ?? {})
  const queue = health.queue

  return (
    <>
      <p className={styles.summary}>
        Overall:{' '}
        <span data-testid="overall-status" className={status === 'ok' ? styles.ok : styles.bad}>
          {status}
        </span>
      </p>
      <p className={styles.summary}>
        Database:{' '}
        <span data-testid="database-status" className={health.database === 'ok' ? styles.ok : styles.bad}>
          {health.database ?? 'unknown'}
        </span>
      </p>

      <h2 id="extensions-heading" className={styles.heading}>
        Extensions
      </h2>
      {extensions.length === 0 ? (
        <p className={styles.muted}>No extensions reported.</p>
      ) : (
        <dl aria-labelledby="extensions-heading" role="list" className={styles.grid}>
          {extensions.map(([name, version]) => (
            <div key={name} role="listitem" className={styles.row}>
              <dt>{name}</dt>
              <dd className={version === 'missing' ? styles.bad : undefined}>{version}</dd>
            </div>
          ))}
        </dl>
      )}

      <h2 id="queue-heading" className={styles.heading}>
        Queue
      </h2>
      <dl aria-labelledby="queue-heading" role="list" className={styles.grid}>
        {QUEUE_LABELS.map(([key, label]) => (
          <div key={key} role="listitem" className={styles.row}>
            <dt>{label}</dt>
            <dd>{queue?.[key] ?? 0}</dd>
          </div>
        ))}
      </dl>
    </>
  )
}
