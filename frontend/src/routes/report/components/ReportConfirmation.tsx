import { CircleCheck, MapPin } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { ReportReceipt } from '../../../api/reports'
import { Button } from '../../../components/ui/Button'
import { Spinner } from '../../../components/ui/Spinner'
import type { ChosenLocation } from '../state/location'
import { locationSummary } from '../state/locationSummary'
import { BlobImage } from './BlobImage'
import { EmergencyBanner, EmergencyNotice } from './EmergencyNotice'
import styles from './ReportConfirmation.module.css'

// The live status line (design screen 5). W1 has no polling (task 46 is W2), so ReportPage leaves this unset and
// nothing shows. useReportStatus will feed it, and `peopleInDanger`, without changing this component.
export type ProcessingStatus =
  | { kind: 'checking' }
  | { kind: 'processed'; damageTypeLabel: string | null }
  | { kind: 'ended' }

export interface ReportConfirmationProps {
  receipt: ReportReceipt
  text?: string
  photo?: Blob
  // What the phone sent, for the accuracy in "Your location ±12 m". The receipt says what the server stored.
  chosen: ChosenLocation
  peopleInDanger?: boolean
  processing?: ProcessingStatus
  onReportAnother: () => void
}

function sentTime(iso: string): string | null {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return null
  // Display only: the receipt is UTC and the phone shows its own local time.
  return new Intl.DateTimeFormat(undefined, { timeStyle: 'short' }).format(date)
}

function ProcessingLine({ status }: { status?: ProcessingStatus }) {
  if (!status || status.kind === 'ended') return null
  if (status.kind === 'checking') return <Spinner label="Checking your report…" />
  return <span>{status.damageTypeLabel ? `Logged as: ${status.damageTypeLabel}` : 'Logged for review.'}</span>
}

export function ReportConfirmation({
  receipt,
  text,
  photo,
  chosen,
  peopleInDanger = false,
  processing,
  onReportAnother,
}: ReportConfirmationProps) {
  const heading = useRef<HTMLHeadingElement>(null)
  const trimmed = text?.trim() ?? ''
  const firstLine = trimmed.split('\n')[0]
  const time = sentTime(receipt.createdAt)

  useEffect(() => {
    heading.current?.focus()
  }, [])

  return (
    <div className={styles.confirmation}>
      {peopleInDanger && <EmergencyBanner />}
      <CircleCheck className={styles.successIcon} aria-hidden="true" focusable="false" />
      <h1 ref={heading} tabIndex={-1} className={styles.title}>
        We got your report
      </h1>
      <p className={styles.lede}>In this demo, it goes to a dispatcher screen. Nobody may read it, so don&apos;t rely on it.</p>

      <div className={styles.card}>
        {photo && <BlobImage blob={photo} alt="Your photo" className={styles.thumb} />}
        <div className={styles.cardBody}>
          {firstLine && <p className={styles.text}>{firstLine}</p>}
          <p className={`${styles.meta} tabular-nums`}>
            <MapPin className={styles.metaIcon} aria-hidden="true" focusable="false" />
            <span>
              {locationSummary(receipt, chosen, trimmed.length > 0)}
              {time && ` · Sent ${time}`}
            </span>
          </p>
        </div>
      </div>

      <div className={styles.processing} role="status" aria-live="polite">
        <ProcessingLine status={processing} />
      </div>

      {!peopleInDanger && <EmergencyNotice />}

      <div>
        <Button variant="secondary" size="lg" onClick={onReportAnother}>
          Report something else
        </Button>
      </div>
    </div>
  )
}
