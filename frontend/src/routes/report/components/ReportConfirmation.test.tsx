import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReportReceipt } from '../../../api/reports'
import { stubObjectUrls } from '../../../test/objectUrl'
import type { ChosenLocation } from '../state/location'
import { EMERGENCY_NOTICE_TEXT } from './EmergencyNotice'
import { locationSummary } from '../state/locationSummary'
import { ReportConfirmation, type ReportConfirmationProps } from './ReportConfirmation'

const RECEIPT: ReportReceipt = {
  reportId: 'r-1',
  clientSubmissionId: 'id-1',
  status: 'received',
  locationSource: 'gps',
  createdAt: '2026-12-22T22:32:00Z',
}
const GPS: ChosenLocation = { kind: 'gps', point: [-121.87, 37.66], accuracyM: 12.2 }

function setup(props: Partial<ReportConfirmationProps> = {}) {
  const onReportAnother = vi.fn()
  render(<ReportConfirmation receipt={RECEIPT} chosen={GPS} text="Big tree down across Maple St" onReportAnother={onReportAnother} {...props} />)
  return { onReportAnother }
}

beforeEach(() => {
  stubObjectUrls()
})

describe('ReportConfirmation', () => {
  it('focuses the heading on mount and shows the demo-honest copy', () => {
    setup()
    expect(screen.getByRole('heading', { name: 'We got your report' })).toHaveFocus()
    expect(screen.getByText("In this demo, it goes to a dispatcher screen. Nobody may read it, so don't rely on it.")).toBeInTheDocument()
  })

  it('summarises the report: first line of text, location and sent time', () => {
    const time = new Intl.DateTimeFormat(undefined, { timeStyle: 'short' }).format(new Date(RECEIPT.createdAt))
    setup({ text: 'Big tree down\nsecond line', photo: new Blob(['j'], { type: 'image/jpeg' }) })
    expect(screen.getByText('Big tree down')).toBeInTheDocument()
    expect(screen.queryByText(/second line/)).not.toBeInTheDocument()
    expect(screen.getByText(`Your location ±12 m · Sent ${time}`)).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Your photo' })).toBeInTheDocument()
  })

  it.each([
    ['gps', GPS, true, 'Your location ±12 m'],
    ['manual', { kind: 'manual', point: [-121.86, 37.67] }, true, 'Pin you placed'],
    ['exif', { kind: 'none' }, false, 'From your photo'],
    ['none', { kind: 'none' }, true, 'No location: from your description'],
    ['none', { kind: 'none' }, false, 'No location'],
  ] as const)('location summary for %s → "%s"', (source, chosen, hasText, expected) => {
    expect(locationSummary({ ...RECEIPT, locationSource: source }, chosen as ChosenLocation, hasText)).toBe(expected)
  })

  it("the receipt's locationSource (exif from the server) drives \"From your photo\"", () => {
    setup({ receipt: { ...RECEIPT, locationSource: 'exif' }, chosen: { kind: 'none' }, text: undefined })
    expect(screen.getByText(/^From your photo/)).toBeInTheDocument()
  })

  it('shows the static notice and no banner by default', () => {
    setup()
    expect(screen.getByText(EMERGENCY_NOTICE_TEXT)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('with peopleInDanger: the red banner comes first in the DOM and the static notice is gone', () => {
    setup({ peopleInDanger: true })
    const alert = screen.getByRole('alert')
    expect(screen.queryByText(EMERGENCY_NOTICE_TEXT)).not.toBeInTheDocument()
    const heading = screen.getByRole('heading', { name: 'We got your report' })
    expect(alert.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getAllByRole('link', { name: 'Call 911' })[0]).toBe(alert.querySelector('a'))
  })

  it('shows no status line in W1 (no polling yet)', () => {
    setup()
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it.each([
    [{ kind: 'checking' as const }, 'Checking your report…'],
    [{ kind: 'processed' as const, damageTypeLabel: 'Fallen tree' }, 'Logged as: Fallen tree'],
    [{ kind: 'processed' as const, damageTypeLabel: null }, 'Logged for review.'],
  ])('status line %o → "%s"', (processing, text) => {
    setup({ processing })
    expect(screen.getByRole('status')).toHaveTextContent(text)
  })

  it('the check ending removes the line quietly', () => {
    setup({ processing: { kind: 'ended' } })
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('"Report something else" is a secondary button that calls back', async () => {
    const { onReportAnother } = setup()
    const button = screen.getByRole('button', { name: 'Report something else' })
    expect(button).toHaveClass('secondary')
    await userEvent.click(button)
    expect(onReportAnother).toHaveBeenCalled()
  })
})
