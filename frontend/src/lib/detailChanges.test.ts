import { describe, expect, it } from 'vitest'
import { REPORT_1, REPORT_2, makeDetail } from '../test/incidentDetailFixtures'
import { reconcileSelection } from './detailChanges'

describe('reconcileSelection', () => {
  it('keeps selected reports that are still here and counts the ones that moved', () => {
    const next = makeDetail({ reports: [REPORT_1, REPORT_2] })

    expect(reconcileSelection(new Set(['r2', 'r3']), next)).toEqual({ kept: new Set(['r2']), dropped: 1 })
  })

  it('drops nothing when every selected report is still here', () => {
    expect(reconcileSelection(new Set(['r1']), makeDetail())).toEqual({ kept: new Set(['r1']), dropped: 0 })
  })

  it('drops everything on a closed incident, where nothing can be selected', () => {
    expect(reconcileSelection(new Set(['r1', 'r2']), makeDetail({ status: 'closed' }))).toEqual({
      kept: new Set(),
      dropped: 2,
    })
  })
})
