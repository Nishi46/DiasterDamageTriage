import { useCallback, useEffect, useRef, useState } from 'react'
import { createReport, type CreateReportOptions, type ReportInput, type ReportReceipt } from '../../../api/reports'
import { isAbortError } from '../../../lib/api'
import { submitWithRetry, type SubmitEvent, type SubmitOutcome } from '../state/submit'

// W1: the report isn't saved on the phone (task 42 is in the cut tier), so there's no IndexedDB step here.

export type FailedOutcome = Exclude<SubmitOutcome<ReportReceipt>, { kind: 'sent' }>

export type SubmitPhase =
  | { kind: 'idle' }
  | { kind: 'sending' }
  | { kind: 'retrying'; retry: number; of: number }
  // `seconds` is the wait as first announced; `secondsLeft` counts down on screen.
  | { kind: 'waitingRateLimit'; seconds: number; secondsLeft: number }
  | { kind: 'failed'; outcome: FailedOutcome }
  | { kind: 'sent'; receipt: ReportReceipt }

export interface UseSubmitReportOptions {
  send?: (input: ReportInput, options: CreateReportOptions) => Promise<ReportReceipt>
  sleep?: (ms: number) => Promise<void>
  createId?: () => string
}

const defaultSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))
const defaultCreateId = () => crypto.randomUUID()

export function isInFlight(phase: SubmitPhase): boolean {
  return phase.kind === 'sending' || phase.kind === 'retrying' || phase.kind === 'waitingRateLimit'
}

export function useSubmitReport({ send = createReport, sleep = defaultSleep, createId = defaultCreateId }: UseSubmitReportOptions = {}) {
  const [phase, setPhase] = useState<SubmitPhase>({ kind: 'idle' })
  const [progress, setProgress] = useState<number | null>(null)
  const [clientSubmissionId, setClientSubmissionId] = useState<string | null>(null)
  // Refs so a submit that's already running sees the current id and busy flag without re-rendering first.
  const idRef = useRef<string | null>(null)
  const busy = useRef(false)
  const countdown = useRef<ReturnType<typeof setInterval> | undefined>(undefined)
  const controller = useRef<AbortController | null>(null)

  const stopCountdown = () => clearInterval(countdown.current)

  useEffect(
    () => () => {
      clearInterval(countdown.current)
      controller.current?.abort()
    },
    [],
  )

  const onEvent = useCallback((event: SubmitEvent) => {
    stopCountdown()
    if (event.type === 'attempt') {
      setProgress(null)
      setPhase((current) => (current.kind === 'retrying' ? current : { kind: 'sending' }))
    } else if (event.type === 'retrying') {
      setPhase({ kind: 'retrying', retry: event.retry, of: event.of })
    } else {
      setPhase({ kind: 'waitingRateLimit', seconds: event.seconds, secondsLeft: event.seconds })
      countdown.current = setInterval(() => {
        setPhase((current) =>
          current.kind === 'waitingRateLimit' && current.secondsLeft > 0
            ? { ...current, secondsLeft: current.secondsLeft - 1 }
            : current,
        )
      }, 1000)
    }
  }, [])

  // The id is made on the first tap and kept across Try again, so a resend after a lost response is a repeat.
  // Resolves with the final phase, or null when the tap was ignored or the send was abandoned.
  const submit = useCallback(
    async (build: (clientSubmissionId: string) => ReportInput): Promise<SubmitPhase | null> => {
      if (busy.current) return null
      busy.current = true
      if (!idRef.current) {
        idRef.current = createId()
        setClientSubmissionId(idRef.current)
      }
      const input = build(idRef.current)
      const abort = new AbortController()
      controller.current = abort
      setPhase({ kind: 'sending' })
      try {
        const outcome = await submitWithRetry(
          () => send(input, { onProgress: setProgress, signal: abort.signal }),
          { sleep, onEvent },
        )
        if (abort.signal.aborted) return null
        const final: SubmitPhase =
          outcome.kind === 'sent' ? { kind: 'sent', receipt: outcome.value } : { kind: 'failed', outcome }
        setPhase(final)
        return final
      } catch (error) {
        if (isAbortError(error) || abort.signal.aborted) return null
        // A bug, not a server answer: show the generic failure rather than leave the form stuck on "Sending…".
        const final: SubmitPhase = { kind: 'failed', outcome: { kind: 'networkFailed' } }
        setPhase(final)
        return final
      } finally {
        stopCountdown()
        busy.current = false
      }
    },
    [createId, onEvent, send, sleep],
  )

  const reset = useCallback(() => {
    controller.current?.abort()
    stopCountdown()
    busy.current = false
    idRef.current = null
    setClientSubmissionId(null)
    setProgress(null)
    setPhase({ kind: 'idle' })
  }, [])

  return { phase, progress, clientSubmissionId, submit, reset }
}
