import { reportsText, shortId } from '../../lib/evidence'
import { formatClockTime } from '../../lib/incidentLabels'
import type { IncidentDetail, IncidentEvent, IncidentReport } from '../../types/incident'
import { Button } from '../ui/Button'
import { Dialog, type DialogProps } from '../ui/Dialog'
import { ErrorSummary } from '../ui/ErrorSummary'
import { Spinner } from '../ui/Spinner'
import styles from './ActionDialogs.module.css'

interface ActionDialogProps {
  detail: IncidentDetail
  sending: boolean
  // A 400 or 422 message from the server; the dialog stays open and shows it.
  error: string | null
  onConfirm: () => void
  onCancel: () => void
  // The button that opened it, for focus on close (see Dialog).
  opener?: DialogProps['opener']
}

const LINE_WORDS = 8
const NOT_AUTOMATIC = 'They won’t be merged back into this one automatically.'

function reportLine(report: IncidentReport, number: number): string {
  const words = report.text?.trim().split(/\s+/) ?? []
  const quote = words.length === 0 ? 'photo only' : `“${words.slice(0, LINE_WORDS).join(' ')}${words.length > LINE_WORDS ? '…' : ''}”`
  return `Report ${number} · ${formatClockTime(report.submittedAt)} · ${quote}`
}

function numbered(detail: IncidentDetail, ids: readonly string[]): string[] {
  return detail.reports.flatMap((report, index) => (ids.includes(report.id) ? [reportLine(report, index + 1)] : []))
}

function Footer({ sending, label, sendingLabel, onConfirm, onCancel }: {
  sending: boolean
  label: string
  sendingLabel: string
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <>
      <Button variant="secondary" ariaDisabled={sending} onClick={onCancel}>
        Cancel
      </Button>
      <Button variant="primary" ariaDisabled={sending} busy={sending} onClick={onConfirm}>
        {sending ? <Spinner label={sendingLabel} /> : label}
      </Button>
    </>
  )
}

function Errors({ error }: { error: string | null }) {
  return <ErrorSummary items={error ? [{ fieldId: '', message: error }] : []} focusKey={error} />
}

export function SplitDialog({ detail, reportIds, sending, error, onConfirm, onCancel, opener }: ActionDialogProps & { reportIds: string[] }) {
  return (
    <Dialog
      title={`Split ${reportsText(reportIds.length)} into a new incident?`}
      onClose={onCancel}
      opener={opener}
      closeDisabled={sending}
      footer={
        <Footer sending={sending} label="Split into new incident" sendingLabel="Splitting…" onConfirm={onConfirm} onCancel={onCancel} />
      }
    >
      <Errors error={error} />
      <ul className={styles.reports}>
        {numbered(detail, reportIds).map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <p className={styles.text}>
        These reports become their own incident with their own priority. {NOT_AUTOMATIC}
      </p>
    </Dialog>
  )
}

export function UndoDialog({ detail, event, sending, error, onConfirm, onCancel, opener }: ActionDialogProps & { event: IncidentEvent }) {
  const moving = detail.reports.filter((report) => report.joinedByEventId === event.id).map((report) => report.id)
  const broughtIn = event.evidence.reportIds ?? []
  const gone = broughtIn.filter((id) => !moving.includes(id)).length
  const absorbed = event.evidence.absorbedIncidentId

  return (
    <Dialog
      title={`Undo the merge from ${formatClockTime(event.createdAt)}?`}
      onClose={onCancel}
      opener={opener}
      closeDisabled={sending}
      footer={<Footer sending={sending} label="Undo merge" sendingLabel="Undoing…" onConfirm={onConfirm} onCancel={onCancel} />}
    >
      <Errors error={error} />
      <dl className={styles.moves}>
        <dt>Moves out:</dt>
        {numbered(detail, moving).map((line) => (
          <dd key={line}>{line}</dd>
        ))}
        {gone > 0 && (
          <>
            <dt>Already gone:</dt>
            <dd>{`${reportsText(gone)} (split off or moved since) — nothing to do`}</dd>
          </>
        )}
      </dl>
      <p className={styles.text}>
        {absorbed ? `Incident ${shortId(absorbed)} comes back with these reports.` : 'They become a new incident.'}
      </p>
      <p className={styles.text}>{NOT_AUTOMATIC}</p>
    </Dialog>
  )
}
