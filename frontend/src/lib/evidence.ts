import type { ClosedReason, IncidentEvent, IncidentReport } from '../types/incident'
import { formatClockTime } from './incidentLabels'

// Words for the incident page (design: Report card, History timeline). Reports are named by number only on the
// cards; anything that outlives the page view names them by sent time, which never changes.

const SHORT_ID_LENGTH = 3
const SECONDS_PER_MINUTE = 60
const SECONDS_PER_HOUR = 3600
const PERCENT = 100

// The one ID rule for the dispatcher screens: 3 characters and an ellipsis; the full ID goes in the accessible name.
export function shortId(id: string): string {
  return `${id.slice(0, SHORT_ID_LENGTH)}…`
}

// The incident page's URL; every link to another incident uses it.
export function incidentPath(id: string): string {
  return `/dispatch/incident?id=${encodeURIComponent(id)}`
}

// The work order page's URL (Feature 8).
export function workOrderPath(id: string): string {
  return `/dispatch/work-order?id=${encodeURIComponent(id)}`
}

export const CLOSED_REASON_WORD: Record<ClosedReason, string> = {
  resolved: 'resolved',
  duplicate: 'duplicate',
  not_actionable: 'not actionable',
  invalid: 'invalid',
}

export function reportsText(count: number): string {
  return count === 1 ? '1 report' : `${count} reports`
}

function present(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function duration(seconds: number): string {
  if (seconds < SECONDS_PER_MINUTE) return `${Math.round(seconds)} s`
  if (seconds < SECONDS_PER_HOUR) return `${Math.round(seconds / SECONDS_PER_MINUTE)} min`
  return `${Math.round(seconds / SECONDS_PER_HOUR)} h`
}

const similarText = (similarity: number) => `${Math.round(similarity * PERCENT)}% similar`

export interface EvidenceValues {
  distanceM?: number | null
  similarity?: number | null
  timeGapS?: number | null
}

// "34 m apart · 91% similar · 7 min apart". Missing values are left out, never shown as "—".
export function formatEvidence({ distanceM, similarity, timeGapS }: EvidenceValues): string {
  const parts: string[] = []
  if (present(distanceM)) parts.push(`${Math.round(distanceM)} m apart`)
  if (present(similarity)) parts.push(similarText(similarity))
  if (present(timeGapS)) parts.push(`${duration(timeGapS)} apart`)
  return parts.join(' · ')
}

// The card's line under the header: why this report is in this incident.
export function joinedBecause(
  report: IncidentReport,
  reports: readonly IncidentReport[],
  history: readonly IncidentEvent[],
): string | null {
  const merge = report.mergeEvidence
  if (merge) {
    if (merge.absorbedIncidentId) {
      const rest = formatEvidence(merge)
      const lead = `Joined when incident ${shortId(merge.absorbedIncidentId)} was merged in`
      return rest ? `${lead} · ${rest}` : lead
    }
    const index = merge.matchedReportId ? reports.findIndex((r) => r.id === merge.matchedReportId) : -1
    let matched: string | null = null
    if (index >= 0) matched = `report ${index + 1}`
    else if (merge.matchedReportSubmittedAt)
      matched = `the report sent at ${formatClockTime(merge.matchedReportSubmittedAt)} (no longer here)`
    const parts: string[] = []
    if (present(merge.distanceM)) parts.push(matched ? `${Math.round(merge.distanceM)} m from ${matched}` : `${Math.round(merge.distanceM)} m apart`)
    if (present(merge.similarity)) parts.push(similarText(merge.similarity))
    if (present(merge.timeGapS)) parts.push(matched ? `${duration(merge.timeGapS)} after it` : `${duration(merge.timeGapS)} apart`)
    return parts.length > 0 ? `Joined because: ${parts.join(' · ')}` : null
  }

  const event = history.find((e) => e.id === report.joinedByEventId)
  if (!event) return null
  if (event.kind === 'undo') return 'Came back when the merge was undone'
  if (event.kind !== 'create') return null
  const source = event.evidence.sourceIncidentId
  if (event.evidence.reason === 'split' && source) return `Moved here from incident ${shortId(source)}`
  if (event.evidence.reason === 'undo' && source) return `Moved here when a merge into incident ${shortId(source)} was undone`
  return 'First report'
}

// A history sentence: text with links to other incidents in between.
export type SentencePart = string | { incidentId: string }

export interface HistorySentence {
  parts: SentencePart[]
  // The secondary line: the evidence and who did it, or what was skipped.
  detail: string | null
}

export function sentenceText(parts: readonly SentencePart[]): string {
  return parts.map((part) => (typeof part === 'string' ? part : `incident ${shortId(part.incidentId)}`)).join('')
}

function actorName(event: IncidentEvent): string {
  return event.actorName ?? event.evidence.actorName ?? 'a dispatcher'
}

function byLine(event: IncidentEvent): string {
  return event.actor === 'system' ? 'by the system' : `by ${actorName(event)}`
}

function count(ids: unknown): number {
  return Array.isArray(ids) ? ids.length : 0
}

export function historySentence(event: IncidentEvent, incidentId: string): HistorySentence {
  const ev = event.evidence
  switch (event.kind) {
    case 'create': {
      if (ev.reason === 'split' && ev.sourceIncidentId)
        return {
          parts: [`Created by splitting ${reportsText(count(ev.reportIds))} from `, { incidentId: ev.sourceIncidentId }],
          detail: byLine(event),
        }
      if (ev.reason === 'undo' && ev.sourceIncidentId)
        return {
          parts: ['Created when a merge into ', { incidentId: ev.sourceIncidentId }, ' was undone'],
          detail: byLine(event),
        }
      return { parts: ['Incident created from 1 report'], detail: null }
    }
    case 'merge': {
      if (ev.absorbedIncidentId && ev.absorbedIncidentId === incidentId && ev.survivorIncidentId)
        return { parts: ['Merged into ', { incidentId: ev.survivorIncidentId }], detail: byLine(event) }
      const evidenceLine = formatEvidence(ev)
      const detail = evidenceLine ? `${evidenceLine} · ${byLine(event)}` : byLine(event)
      if (ev.absorbedIncidentId)
        return {
          parts: ['Merged ', { incidentId: ev.absorbedIncidentId }, ` (${reportsText(count(ev.reportIds))})`],
          detail,
        }
      return { parts: [`Merged ${reportsText(count(ev.reportIds))}`], detail }
    }
    case 'split':
      return {
        parts: [`Split ${reportsText(count(ev.reportIds))} into `, ...(ev.newIncidentId ? [{ incidentId: ev.newIncidentId }] : ['a new incident'])],
        detail: byLine(event),
      }
    case 'undo': {
      const moved = count(ev.reportIdsMoved)
      if (ev.targetIncidentId === incidentId)
        return { parts: [`Restored by ${actorName(event)}: ${reportsText(moved)} came back`], detail: null }
      const skipped = count(ev.reportIdsSkipped)
      return {
        parts: [
          `Undone by ${actorName(event)}: moved ${reportsText(moved)} to `,
          ...(ev.targetIncidentId ? [{ incidentId: ev.targetIncidentId }] : ['a new incident']),
        ],
        detail: skipped > 0 ? `${reportsText(skipped)} ${skipped === 1 ? 'was' : 'were'} already gone` : null,
      }
    }
    case 'status_change': {
      if (ev.to === 'open') return { parts: [`Reopened by ${actorName(event)}`], detail: null }
      const reason = ev.reason && ev.reason in CLOSED_REASON_WORD ? CLOSED_REASON_WORD[ev.reason as ClosedReason] : null
      const note = ev.note ? `: “${ev.note}”` : ''
      return { parts: [`Closed by ${actorName(event)}${reason ? ` — ${reason}` : ''}${note}`], detail: null }
    }
    case 'work_order_drafted':
      return { parts: ['Work order drafted'], detail: null }
    case 'work_order_approved':
      return { parts: [`Work order approved by ${actorName(event)}`], detail: null }
    case 'work_order_rejected':
      return { parts: [`Work order rejected by ${actorName(event)}`], detail: null }
  }
}

// The undo button's accessible name says which merge it reverses.
export function undoLabel(event: IncidentEvent): string {
  return `Undo merge of ${reportsText(count(event.evidence.reportIds))} from ${formatClockTime(event.createdAt)}`
}
