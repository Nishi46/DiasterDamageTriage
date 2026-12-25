import { ChevronDown } from 'lucide-react'
import { useId, useState } from 'react'
import { Link } from 'react-router'
import { historySentence, incidentPath, shortId, undoLabel, type SentencePart } from '../../lib/evidence'
import { formatClockTime } from '../../lib/incidentLabels'
import type { IncidentDetail, IncidentEvent } from '../../types/incident'
import { Button } from '../ui/Button'
import styles from './IncidentHistory.module.css'

export interface IncidentHistoryProps {
  detail: IncidentDetail
  onUndo: (event: IncidentEvent) => void
}

function Sentence({ parts }: { parts: SentencePart[] }) {
  return (
    <>
      {parts.map((part, index) =>
        typeof part === 'string' ? (
          <span key={index}>{part}</span>
        ) : (
          <Link key={index} to={incidentPath(part.incidentId)} aria-label={`incident ${part.incidentId}`}>
            incident {shortId(part.incidentId)}
          </Link>
        ),
      )}
    </>
  )
}

// The history timeline, newest first (design: History timeline). On mobile it's an accordion, collapsed by
// default; every event shows when open (D14 cut "Show all"). From --bp-tablet it's always expanded.
export function IncidentHistory({ detail, onUndo }: IncidentHistoryProps) {
  const [expanded, setExpanded] = useState(false)
  const titleId = useId()
  const listId = useId()
  const open = detail.status === 'open'
  const count = detail.history.length

  return (
    <section className={styles.section} aria-labelledby={titleId}>
      <h2 id={titleId} className={styles.title}>
        <span className={styles.desktopTitle}>History</span>
        <button
          type="button"
          className={styles.toggle}
          aria-expanded={expanded}
          aria-controls={listId}
          onClick={() => setExpanded((value) => !value)}
        >
          {`History (${count} ${count === 1 ? 'event' : 'events'})`}
          <ChevronDown
            className={[styles.chevron, expanded ? styles.chevronOpen : ''].join(' ')}
            aria-hidden="true"
            focusable="false"
          />
        </button>
      </h2>
      <ol id={listId} className={[styles.list, expanded ? '' : styles.collapsed].join(' ')} aria-label="History">
        {detail.history.map((event) => {
          const sentence = historySentence(event, detail.id)
          return (
            <li key={event.id} className={styles.row}>
              <time className={styles.time} dateTime={event.createdAt}>
                {formatClockTime(event.createdAt)}
              </time>
              <div className={styles.content}>
                <p className={styles.sentence}>
                  <span>
                    <Sentence parts={sentence.parts} />
                  </span>
                  {event.undoneByEventId && <span className={styles.chip}>Undone</span>}
                </p>
                {sentence.detail && <p className={styles.detail}>{sentence.detail}</p>}
                {open && event.canUndo && (
                  <div>
                    <Button variant="secondary" aria-label={undoLabel(event)} onClick={() => onUndo(event)}>
                      Undo this merge
                    </Button>
                  </div>
                )}
              </div>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
