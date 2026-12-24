import { describe, expect, it } from 'vitest'
import { makeIncident } from '../test/incidentFixtures'
import type { IncidentListItem } from '../types/incident'
import { COLLAPSE_ABOVE, describeTag, diffForTags } from './listChanges'
import { priorityBand } from './priority'

function row(id: string, priority: number | null = 50): IncidentListItem {
  return makeIncident({ id, priority, priorityBand: priorityBand(priority) })
}

const ids = (n: number, prefix = 'r') => Array.from({ length: n }, (_, i) => `${prefix}${i}`)

describe('diffForTags', () => {
  it('tags a new incident', () => {
    const diff = diffForTags([row('a')], [row('n'), row('a')])

    expect(diff.tags.get('n')).toEqual({ kind: 'new' })
    expect(diff.tags.has('a')).toBe(false)
    expect(diff.collapsed).toBeNull()
  })

  it('a move of 2 places gets no tag, a move of 3 does', () => {
    const before = ids(6).map((id) => row(id))
    const movedTwo = [before[2], before[0], before[1], ...before.slice(3)]
    const movedThree = [before[3], before[0], before[1], before[2], ...before.slice(4)]

    expect(diffForTags(before, movedTwo).tags.size).toBe(0)
    expect(diffForTags(before, movedThree).tags.get('r3')).toEqual({ kind: 'moved', direction: 'up', places: 3 })
  })

  it('a change inside one band is not meaningful (55 → 60)', () => {
    const diff = diffForTags([row('a', 55)], [row('a', 60)])

    expect(diff.tags.size).toBe(0)
  })

  it('a band change is tagged with both values (55 → 72)', () => {
    const diff = diffForTags([row('a', 55)], [row('a', 72)])

    expect(diff.tags.get('a')).toEqual({
      kind: 'band',
      priority: 72,
      band: 'high',
      previousPriority: 55,
      previousBand: 'medium',
    })
  })

  it('a newly ranked incident counts as a band change', () => {
    const diff = diffForTags([row('a', null)], [row('a', 45)])

    expect(diff.tags.get('a')).toMatchObject({ kind: 'band', band: 'medium', previousBand: null })
  })

  it(`collapses above ${COLLAPSE_ABOVE} changes: 6 changes → no tags, collapsed 6`, () => {
    const next = ids(6, 'n').map((id) => row(id))
    const diff = diffForTags([row('a')], [row('a'), ...next])

    expect(diff.tags.size).toBe(0)
    expect(diff.collapsed).toBe(6)
  })

  it(`exactly ${COLLAPSE_ABOVE} changes still get tags`, () => {
    const next = ids(5, 'n').map((id) => row(id))

    expect(diffForTags([row('a')], [row('a'), ...next]).tags.size).toBe(5)
  })

  it('newHigh counts only new High rows, collapsed or not', () => {
    const diff = diffForTags([row('a', 55)], [row('h1', 90), row('h2', 70), row('m', 50), row('a', 80)])

    expect(diff.newHigh).toBe(2)
  })

  it('a removed incident is not tagged', () => {
    expect(diffForTags([row('a'), row('b')], [row('a')]).tags.size).toBe(0)
  })
})

describe('describeTag', () => {
  it('words each kind of change', () => {
    expect(describeTag({ kind: 'new' })).toBe('Updated: new')
    expect(
      describeTag({ kind: 'band', priority: 82, band: 'high', previousPriority: 55, previousBand: 'medium' }),
    ).toBe('Updated: now 82 High (was 55 Medium)')
    expect(describeTag({ kind: 'moved', direction: 'up', places: 4 })).toBe('Updated: moved up 4')
    expect(describeTag({ kind: 'moved', direction: 'down', places: 3 })).toBe('Updated: moved down 3')
  })

  it('words a change from or to Not ranked', () => {
    expect(
      describeTag({ kind: 'band', priority: 45, band: 'medium', previousPriority: null, previousBand: null }),
    ).toBe('Updated: now 45 Medium (was Not ranked)')
    expect(
      describeTag({ kind: 'band', priority: null, band: null, previousPriority: 45, previousBand: 'medium' }),
    ).toBe('Updated: now Not ranked (was 45 Medium)')
  })
})
