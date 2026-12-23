import { CloudOff, RefreshCw } from 'lucide-react'
import { useEffect, useReducer, useRef, useState } from 'react'
import type { AppConfig } from '../../api/config'
import type { CreateReportOptions, ReportInput, ReportReceipt } from '../../api/reports'
import { ErrorSummary } from '../../components/ui/ErrorSummary'
import { StatusLine } from '../../components/ui/StatusLine'
import { DESCRIPTION_FIELD_ID, DescriptionField } from './components/DescriptionField'
import { EmergencyNotice } from './components/EmergencyNotice'
import { LOCATION_FIELD_ID, LocationPicker } from './components/LocationPicker'
import { PHOTO_FIELD_ID, PhotoPicker, type PhotoState, type PreparePhoto } from './components/PhotoPicker'
import { SendBar, type SendBarHint } from './components/SendBar'
import { isInFlight, useSubmitReport, type FailedOutcome, type SubmitPhase } from './hooks/useSubmitReport'
import { initialLocationState, locationReducer, type ChosenLocation } from './state/location'
import { describeRejection } from './state/rejection'
import styles from './ReportForm.module.css'

export interface SentReport {
  receipt: ReportReceipt
  text: string
  photo?: Blob
  chosen: ChosenLocation
}

export interface ReportFormProps {
  config: AppConfig
  onSent: (report: SentReport) => void
  // Move focus to the page heading on mount ("Report something else").
  focusHeading?: boolean
  // Test seams; the defaults are the real upload, timer and photo preparation.
  send?: (input: ReportInput, options: CreateReportOptions) => Promise<ReportReceipt>
  sleep?: (ms: number) => Promise<void>
  prepare?: PreparePhoto
}

const FIELD_IDS = { photo: PHOTO_FIELD_ID, text: DESCRIPTION_FIELD_ID, location: LOCATION_FIELD_ID }

function buttonLabel(phase: SubmitPhase): string {
  if (isInFlight(phase)) return 'Sending…'
  return phase.kind === 'failed' ? 'Try again' : 'Send report'
}

function failureOf(phase: SubmitPhase): FailedOutcome | null {
  return phase.kind === 'failed' ? phase.outcome : null
}

// Screens 1–4 of the design. W1 simplifications (week-1-slice.md): the report isn't saved on the phone, there's no
// passcode gate, and no offline line or keyboard handling (tasks 42, 47 and 54 come later or are cut).
export function ReportForm({ config, onSent, focusHeading = false, send, sleep, prepare }: ReportFormProps) {
  const [text, setText] = useState('')
  const [photo, setPhoto] = useState<PhotoState>({ status: 'empty' })
  const [location, dispatchLocation] = useReducer(locationReducer, initialLocationState)
  const [attempts, setAttempts] = useState(0)
  const [rateLimitBlocked, setRateLimitBlocked] = useState(false)
  const { phase, progress, submit } = useSubmitReport({ send, sleep })

  const heading = useRef<HTMLHeadingElement>(null)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const blockTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useEffect(() => {
    if (focusHeading) heading.current?.focus()
  }, [focusHeading])

  useEffect(() => () => clearTimeout(blockTimer.current), [])

  const inFlight = isInFlight(phase)
  const preparing = photo.status === 'preparing'
  const hasContent = text.trim().length > 0 || photo.status === 'ready'
  const hint: SendBarHint = preparing ? 'photoPreparing' : hasContent ? null : 'needContent'
  const failure = failureOf(phase)
  const rejection = describeRejection(failure, { townName: config.townName, maxPhotoBytes: config.maxPhotoBytes, ids: FIELD_IDS })

  const handleSend = async () => {
    const readyPhoto = photo.status === 'ready' ? photo.photo : undefined
    const chosen = location.chosen
    const result = await submit((clientSubmissionId) => ({
      clientSubmissionId,
      text,
      photo: readyPhoto ? { blob: readyPhoto.blob, fileName: readyPhoto.fileName } : undefined,
      location: chosen,
      exif: readyPhoto?.exif,
      submittedAt: new Date().toISOString(),
    }))
    if (!result) return
    if (result.kind === 'sent') {
      onSent({ receipt: result.receipt, text: text.trim(), photo: readyPhoto?.blob, chosen })
      return
    }
    if (result.kind !== 'failed') return
    setAttempts((n) => n + 1)
    const outcome = result.outcome
    if (outcome.kind === 'rejected' && outcome.code === 'OUTSIDE_SERVICE_AREA') {
      dispatchLocation({ type: 'serverOutsideArea' })
    }
    if (outcome.kind === 'rateLimited') {
      setRateLimitBlocked(true)
      clearTimeout(blockTimer.current)
      // Without a Retry-After, a minute matches "try again in a few minutes" without locking anyone out for long.
      blockTimer.current = setTimeout(() => setRateLimitBlocked(false), (outcome.retryAfterS ?? 60) * 1000)
    }
  }

  const focusPhoto = () => document.getElementById(PHOTO_FIELD_ID)?.focus()

  return (
    <div className={styles.layout}>
      <form className={styles.form} noValidate onSubmit={(event) => event.preventDefault()}>
        <div className={styles.intro}>
          <h1 ref={heading} tabIndex={-1} className={styles.title}>
            Report storm damage
          </h1>
          <p className={styles.lede}>Fallen trees, flooding, road damage or downed lines. Takes a minute.</p>
        </div>

        <ErrorSummary items={rejection.items} focusKey={attempts} />

        <EmergencyNotice />

        <div className={[styles.fields, inFlight ? styles.locked : ''].filter(Boolean).join(' ')}>
          <PhotoPicker maxBytes={config.maxPhotoBytes} onChange={setPhoto} error={rejection.photoError} locked={inFlight} prepare={prepare} />
          <DescriptionField
            value={text}
            onChange={setText}
            maxLength={config.maxTextLength}
            error={rejection.textError}
            locked={inFlight}
            textareaRef={textarea}
          />
        </div>
        <LocationPicker
          townName={config.townName}
          townBbox={config.townBbox}
          townCenter={config.townCenter}
          goodAccuracyM={config.goodAccuracyM}
          state={location}
          dispatch={dispatchLocation}
          hasText={text.trim().length > 0}
          hasPhoto={photo.status === 'ready'}
          onDescribeInstead={() => textarea.current?.focus()}
          locked={inFlight}
        />

        <div className={styles.sendStatus} aria-live="polite">
          <SendStatus phase={phase} progress={progress} hasPhoto={photo.status === 'ready'} />
        </div>

        <SendBar
          label={buttonLabel(phase)}
          hint={hint}
          ariaDisabled={!hasContent || preparing || inFlight || rateLimitBlocked}
          busy={inFlight}
          onSend={handleSend}
          onFocusPhoto={focusPhoto}
        />
      </form>

      <aside className={styles.aside} aria-labelledby="report-demo-aside">
        <h2 id="report-demo-aside" className={styles.asideTitle}>
          In this demo
        </h2>
        <ol className={styles.asideList}>
          <li>Reports like yours are grouped when they describe the same damage.</li>
          <li>A dispatcher sees them ranked on a map.</li>
          <li>They approve or reject a drafted work order.</li>
        </ol>
        <p className={styles.asideNote}>Reports here are made up, and no real crew is sent.</p>
      </aside>
    </div>
  )
}

function SendStatus({ phase, progress, hasPhoto }: { phase: SubmitPhase; progress: number | null; hasPhoto: boolean }) {
  switch (phase.kind) {
    case 'sending': {
      if (!hasPhoto) return <StatusLine tone="neutral">Sending…</StatusLine>
      const percent = Math.round((progress ?? 0) * 100)
      return (
        <div className={styles.progress}>
          <p className={styles.progressText}>
            Sending photo…{' '}
            {/* The number changes many times a second: shown, not announced. */}
            <span className="tabular-nums" aria-hidden="true">
              {percent}%
            </span>
          </p>
          <div className={styles.progressTrack} aria-hidden="true">
            <div className={styles.progressBar} style={{ width: `${percent}%` }} />
          </div>
        </div>
      )
    }
    case 'retrying':
      return (
        <StatusLine tone="warning" icon={RefreshCw}>
          Weak signal. Retrying ({phase.retry} of {phase.of})…
        </StatusLine>
      )
    case 'waitingRateLimit':
      return (
        <StatusLine tone="neutral">
          {/* Screen readers hear the start only; the countdown updates on screen. */}
          <span className="visually-hidden">
            Lots of reports from this connection. Sending automatically in {phase.seconds} s.
          </span>
          <span aria-hidden="true" className="tabular-nums">
            Lots of reports from this connection. Sending automatically in {phase.secondsLeft} s.
          </span>
        </StatusLine>
      )
    case 'failed':
      if (phase.outcome.kind === 'networkFailed') {
        return (
          <StatusLine tone="warning" icon={CloudOff}>
            Couldn&apos;t send. Keep this page open and try again when you have signal.
          </StatusLine>
        )
      }
      if (phase.outcome.kind === 'rateLimited') {
        return <StatusLine tone="neutral">Too many reports from this connection. Try again in a few minutes.</StatusLine>
      }
      return null
    default:
      return null
  }
}
