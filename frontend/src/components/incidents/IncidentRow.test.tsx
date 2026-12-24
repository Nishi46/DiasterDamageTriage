import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { makeIncident, makeRanked } from '../../test/incidentFixtures'
import { IncidentRow } from './IncidentRow'
import { rowAccessibleName } from './rowAccessibleName'

const NOW = Date.parse('2026-12-22T14:06:11Z')

function renderRow(item = makeRanked(), selected = false) {
  render(
    <div role="listbox" aria-label="Incidents">
      <IncidentRow item={item} optionId="opt" selected={selected} active={false} now={NOW} onClick={() => {}} />
    </div>,
  )
  return screen.getByRole('option')
}

function line3(option: HTMLElement): string {
  return option.querySelector('[data-line="3"]')?.textContent ?? ''
}

describe('rowAccessibleName', () => {
  it('matches the design example', () => {
    const item = makeRanked({ peopleInDanger: true, summary: 'Large oak across both lanes of Main St.' })
    expect(rowAccessibleName(item)).toBe(
      'High priority 82, Fallen tree, may be an emergency, Large oak across both lanes of Main St, ' +
        'road is blocked and 3 more reasons, plus or minus 35 metres from GPS',
    )
  })

  it('names an unranked, unclassified incident with an unknown location', () => {
    const item = makeIncident({ damageType: null, locationSource: 'none', centroid: null, radiusM: null, summary: null })
    expect(rowAccessibleName(item)).toBe('Not ranked yet, Unclassified, location unknown')
  })

  it('says one more reason in the singular, and mentions capped and closed', () => {
    const item = makeRanked({
      priority: 100,
      priorityCapped: true,
      status: 'closed',
      priorityReasons: [
        { code: 'A', label: 'Road is blocked', points: 60 },
        { code: 'B', label: 'Live wire', points: 52 },
      ],
    })
    expect(rowAccessibleName(item)).toContain('road is blocked and 1 more reason,')
    expect(rowAccessibleName(item)).toContain('priority capped')
    expect(rowAccessibleName(item)).toContain('closed')
  })
})

describe('IncidentRow', () => {
  it('is an option named by the accessible-name builder', () => {
    const item = makeRanked()
    const option = renderRow(item)
    expect(option).toHaveAccessibleName(rowAccessibleName(item))
    expect(option).toHaveAttribute('aria-selected', 'false')
  })

  it('shows type, summary and line 3 in the designed order', () => {
    const option = renderRow(makeRanked({ peopleInDanger: true, priorityCapped: true }))

    expect(option).toHaveTextContent('Fallen tree')
    expect(option).toHaveTextContent('Large oak across both lanes of Main St.')
    expect(line3(option)).toBe('May be an emergency · Road is blocked · +3 more · ±35 m · GPS · (capped) · 4m')
  })

  it('starts line 3 with "Not ranked yet" for an unranked incident (week 1: every incident)', () => {
    const option = renderRow(makeIncident())

    expect(line3(option)).toMatch(/^Not ranked yet · /)
    expect(option).toHaveTextContent('Not ranked')
    expect(option).toHaveTextContent('…')
  })

  it('shows "Location unknown" with the MapPinOff icon', () => {
    const option = renderRow(makeIncident({ locationSource: 'none', centroid: null, radiusM: null }))

    expect(line3(option)).toContain('Location unknown')
    expect(option.querySelector('.lucide-map-pin-off')).not.toBeNull()
  })

  it('puts "(capped)" on line 3 only, never in the badge', () => {
    const option = renderRow(makeRanked({ priority: 100, priorityCapped: true }))
    const badge = option.querySelector('[data-part="badge"]')

    expect(line3(option)).toContain('(capped)')
    expect(badge?.textContent).not.toContain('capped')
  })

  it('marks the selected row', () => {
    const option = renderRow(makeRanked(), true)
    expect(option).toHaveAttribute('aria-selected', 'true')
  })

  it('shows an Updated tag in words, adds it to the name and marks the row', () => {
    const item = makeRanked()
    render(
      <div role="listbox" aria-label="Incidents">
        <IncidentRow
          item={item}
          optionId="opt"
          selected={false}
          active={false}
          now={NOW}
          tag="Updated: now 82 High (was 55 Medium)"
          onClick={() => {}}
        />
      </div>,
    )
    const option = screen.getByRole('option')

    expect(option).toHaveTextContent('Updated: now 82 High (was 55 Medium)')
    expect(option).toHaveAccessibleName(`${rowAccessibleName(item)}, updated: now 82 High (was 55 Medium)`)
    expect(option).toHaveAttribute('data-updated', 'true')
    expect(option).toHaveAttribute('data-incident-id', item.id)
  })

  it('has no tag and no updated mark by default', () => {
    const option = renderRow()

    expect(option).not.toHaveTextContent('Updated')
    expect(option).not.toHaveAttribute('data-updated')
  })
})
