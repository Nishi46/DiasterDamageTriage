import { describe, expect, it } from 'vitest'
import {
  EVENT_CREATE,
  EVENT_MERGE_2,
  REPORT_1,
  REPORT_2,
  REPORT_3,
  T_REPORT_1,
  evidence,
  makeEvent,
  makeReport,
} from '../test/incidentDetailFixtures'
import { formatClockTime } from './incidentLabels'
import { formatEvidence, historySentence, joinedBecause, sentenceText, shortId, undoLabel } from './evidence'

const HERE = '6f1aaaaa'
const OTHER = '9c3bbbbb'

describe('shortId', () => {
  it('keeps 3 characters and an ellipsis', () => {
    expect(shortId('77d0c3e1-0000')).toBe('77d…')
  })
})

describe('formatEvidence', () => {
  it('joins distance, similarity and time gap', () => {
    expect(formatEvidence({ distanceM: 34.4, similarity: 0.912, timeGapS: 420 })).toBe(
      '34 m apart · 91% similar · 7 min apart',
    )
  })

  it('leaves out missing values', () => {
    expect(formatEvidence({ distanceM: null, similarity: 0.84, timeGapS: undefined })).toBe('84% similar')
    expect(formatEvidence({})).toBe('')
  })

  it('says seconds under a minute and hours past one', () => {
    expect(formatEvidence({ timeGapS: 40 })).toBe('40 s apart')
    expect(formatEvidence({ timeGapS: 7200 })).toBe('2 h apart')
  })
})

describe('joinedBecause', () => {
  const reports = [REPORT_1, REPORT_2, REPORT_3]
  const history = [EVENT_MERGE_2, EVENT_CREATE]

  it('names the matched report by its number', () => {
    expect(joinedBecause(REPORT_3, reports, history)).toBe(
      'Joined because: 34 m from report 1 · 91% similar · 7 min after it',
    )
  })

  it('names a matched report that left by its sent time', () => {
    const report = makeReport({ id: 'r9', mergeEvidence: evidence({ matchedReportId: 'gone' }) })
    expect(joinedBecause(report, [REPORT_1, report], history)).toBe(
      `Joined because: 34 m from the report sent at ${formatClockTime(T_REPORT_1)} (no longer here) · 91% similar · 7 min after it`,
    )
  })

  it('says which incident was merged in for an absorbed report', () => {
    const report = makeReport({
      id: 'r9',
      mergeEvidence: evidence({ matchedReportId: null, distanceM: null, similarity: null, timeGapS: null, absorbedIncidentId: '77d1111' }),
    })
    expect(joinedBecause(report, [REPORT_1, report], history)).toBe('Joined when incident 77d… was merged in')
  })

  it('reads "First report" for the report that created the incident', () => {
    expect(joinedBecause(REPORT_1, reports, history)).toBe('First report')
  })

  it('says where a report split off from', () => {
    const create = makeEvent({ id: 'e-split', evidence: { reason: 'split', reportIds: ['r1'], sourceIncidentId: OTHER } })
    const report = makeReport({ joinedByEventId: 'e-split' })
    expect(joinedBecause(report, [report], [create])).toBe('Moved here from incident 9c3…')
  })

  it('says a report moved here when a merge was undone', () => {
    const create = makeEvent({ id: 'e-new', evidence: { reason: 'undo', reportIds: ['r1'], sourceIncidentId: OTHER } })
    const report = makeReport({ joinedByEventId: 'e-new' })
    expect(joinedBecause(report, [report], [create])).toBe('Moved here when a merge into incident 9c3… was undone')
  })

  it('says a report came back when its merge was undone', () => {
    const undo = makeEvent({ id: 'e-undo', kind: 'undo', evidence: { targetIncidentId: HERE, restored: true } })
    const report = makeReport({ joinedByEventId: 'e-undo' })
    expect(joinedBecause(report, [report], [undo])).toBe('Came back when the merge was undone')
  })
})

describe('historySentence', () => {
  const text = (event: Parameters<typeof historySentence>[0]) => {
    const sentence = historySentence(event, HERE)
    return { sentence: sentenceText(sentence.parts), detail: sentence.detail }
  }

  it('describes a created incident', () => {
    expect(text(EVENT_CREATE)).toEqual({ sentence: 'Incident created from 1 report', detail: null })
  })

  it('describes a plain merge with its evidence and the actor', () => {
    expect(text(EVENT_MERGE_2)).toEqual({
      sentence: 'Merged 1 report',
      detail: '61 m apart · 84% similar · 3 min apart · by the system',
    })
  })

  it('describes an absorbed incident on the survivor, linking to it', () => {
    const event = makeEvent({
      kind: 'merge',
      evidence: { reportIds: ['a', 'b'], absorbedIncidentId: '77d2222', survivorIncidentId: HERE },
    })
    const sentence = historySentence(event, HERE)
    expect(sentenceText(sentence.parts)).toBe('Merged incident 77d… (2 reports)')
    expect(sentence.parts).toContainEqual({ incidentId: '77d2222' })
    expect(sentence.detail).toBe('by the system')
  })

  it('describes the absorbed half on the absorbed incident', () => {
    const event = makeEvent({
      kind: 'merge',
      evidence: { reportIds: ['a'], absorbedIncidentId: HERE, survivorIncidentId: OTHER },
    })
    expect(text(event).sentence).toBe('Merged into incident 9c3…')
  })

  it('describes a split on the source and on the new incident', () => {
    const split = makeEvent({
      kind: 'split',
      actor: 'dispatcher',
      actorName: 'Sam',
      evidence: { reportIds: ['a', 'b'], newIncidentId: OTHER },
    })
    expect(text(split)).toEqual({ sentence: 'Split 2 reports into incident 9c3…', detail: 'by Sam' })

    const created = makeEvent({
      actor: 'dispatcher',
      actorName: 'Sam',
      evidence: { reason: 'split', reportIds: ['a', 'b'], sourceIncidentId: '6f1cccc' },
    })
    expect(text(created).sentence).toBe('Created by splitting 2 reports from incident 6f1…')
  })

  it('describes an undo on the source, with skipped reports', () => {
    const undo = makeEvent({
      kind: 'undo',
      actor: 'dispatcher',
      actorName: 'Sam',
      evidence: { reportIdsMoved: ['a'], reportIdsSkipped: ['b'], targetIncidentId: OTHER, restored: false },
    })
    expect(text(undo)).toEqual({
      sentence: 'Undone by Sam: moved 1 report to incident 9c3…',
      detail: '1 report was already gone',
    })
  })

  it('describes an undo on the restored incident', () => {
    const undo = makeEvent({
      kind: 'undo',
      actor: 'dispatcher',
      actorName: 'Sam',
      evidence: { reportIdsMoved: ['a', 'b'], reportIdsSkipped: [], targetIncidentId: HERE, restored: true },
    })
    expect(text(undo).sentence).toBe('Restored by Sam: 2 reports came back')
  })

  it('describes close and reopen', () => {
    const closed = makeEvent({
      kind: 'status_change',
      actor: 'dispatcher',
      actorName: 'Sam',
      evidence: { from: 'open', to: 'closed', reason: 'resolved', note: 'Crew cleared it' },
    })
    expect(text(closed).sentence).toBe('Closed by Sam — resolved: “Crew cleared it”')

    const noNote = makeEvent({
      kind: 'status_change',
      actor: 'dispatcher',
      actorName: 'Sam',
      evidence: { from: 'open', to: 'closed', reason: 'not_actionable', note: null },
    })
    expect(text(noNote).sentence).toBe('Closed by Sam — not actionable')

    const reopened = makeEvent({
      kind: 'status_change',
      actor: 'dispatcher',
      actorName: 'Sam',
      evidence: { from: 'closed', to: 'open' },
    })
    expect(text(reopened).sentence).toBe('Reopened by Sam')
  })

  it('describes work order events', () => {
    expect(text(makeEvent({ kind: 'work_order_drafted' })).sentence).toBe('Work order drafted')
    expect(text(makeEvent({ kind: 'work_order_approved', actorName: 'Sam' })).sentence).toBe('Work order approved by Sam')
    expect(text(makeEvent({ kind: 'work_order_rejected', actorName: 'Sam' })).sentence).toBe('Work order rejected by Sam')
  })
})

describe('undoLabel', () => {
  it('names the merge by its report count and time', () => {
    expect(undoLabel(EVENT_MERGE_2)).toBe(`Undo merge of 1 report from ${formatClockTime(EVENT_MERGE_2.createdAt)}`)
  })
})
