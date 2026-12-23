import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getConfig, type AppConfig } from '../../api/config'
import { createReport, type ReportReceipt } from '../../api/reports'
import { ApiError } from '../../lib/api'
import { stubObjectUrls } from '../../test/objectUrl'
import ReportPage from './ReportPage'

vi.mock('../../api/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/config')>()),
  getConfig: vi.fn(),
}))
vi.mock('../../api/reports', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/reports')>()),
  createReport: vi.fn(),
}))
vi.mock('./components/PinDropMap', () => ({ default: () => <div data-testid="pin-map" /> }))

const CONFIG: AppConfig = {
  townName: 'Pleasanton',
  townBbox: [-121.95, 37.61, -121.8, 37.71],
  townCenter: [-121.8747, 37.6624],
  passcodeRequired: false,
  voiceEnabled: false,
  goodAccuracyM: 100,
  maxPhotoBytes: 10 * 1024 * 1024,
  maxTextLength: 2000,
}

const RECEIPT: ReportReceipt = {
  reportId: 'r-1',
  clientSubmissionId: 'x',
  status: 'received',
  locationSource: 'none',
  createdAt: '2026-12-22T22:32:00Z',
}

const mockedGetConfig = vi.mocked(getConfig)
const mockedCreateReport = vi.mocked(createReport)
const FOOTER = 'Portfolio prototype · not operated by Pleasanton · reports are not monitored'

beforeEach(() => {
  stubObjectUrls()
  mockedGetConfig.mockReset()
  mockedCreateReport.mockReset()
})

afterEach(() => {
  vi.useRealTimers()
})

async function sendText(value: string) {
  await userEvent.type(await screen.findByLabelText("What's damaged? (optional)"), value)
  await userEvent.click(screen.getByRole('button', { name: 'Send report' }))
}

describe('ReportPage', () => {
  it('shows the start-up line, then the form with the town in the header and footer', async () => {
    let resolve: (config: AppConfig) => void = () => undefined
    mockedGetConfig.mockReturnValue(new Promise((r) => (resolve = r)))
    render(<ReportPage />)
    expect(screen.getByText('Getting things ready…')).toBeInTheDocument()
    expect(screen.getByText('Storm Damage Reports')).toBeInTheDocument()

    await act(async () => resolve(CONFIG))
    expect(screen.getByRole('heading', { level: 1, name: 'Report storm damage' })).toBeInTheDocument()
    expect(screen.getByText('Storm Damage Reports · Pleasanton')).toBeInTheDocument()
    expect(screen.getByText(FOOTER)).toBeInTheDocument()
  })

  it('a failed start-up offers Try again', async () => {
    mockedGetConfig.mockRejectedValueOnce(new ApiError('down', 500)).mockResolvedValueOnce(CONFIG)
    render(<ReportPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'Report storm damage' })).toBeInTheDocument()
  })

  it('text only → confirmation, still with the prototype footer', async () => {
    mockedGetConfig.mockResolvedValue(CONFIG)
    mockedCreateReport.mockResolvedValue(RECEIPT)
    render(<ReportPage />)
    await sendText('Tree down on Main')
    expect(await screen.findByRole('heading', { name: 'We got your report' })).toHaveFocus()
    expect(screen.getByText('Tree down on Main')).toBeInTheDocument()
    expect(screen.getByText(/^No location: from your description/)).toBeInTheDocument()
    expect(screen.getByText(FOOTER)).toBeInTheDocument()
  })

  it('network fails twice then succeeds: 3 requests with one id, then the confirmation', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    mockedGetConfig.mockResolvedValue(CONFIG)
    mockedCreateReport
      .mockRejectedValueOnce(new ApiError('offline', 0))
      .mockRejectedValueOnce(new ApiError('offline', 0))
      .mockResolvedValueOnce(RECEIPT)
    render(<ReportPage />)
    await sendText('Tree down')
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(await screen.findByRole('heading', { name: 'We got your report' })).toBeInTheDocument()
    expect(mockedCreateReport).toHaveBeenCalledTimes(3)
    const ids = new Set(mockedCreateReport.mock.calls.map(([input]) => input.clientSubmissionId))
    expect(ids.size).toBe(1)
  })

  it('"Report something else" gives an empty form with focus on the heading and a new id', async () => {
    mockedGetConfig.mockResolvedValue(CONFIG)
    mockedCreateReport.mockResolvedValue(RECEIPT)
    render(<ReportPage />)
    await sendText('First')
    await userEvent.click(await screen.findByRole('button', { name: 'Report something else' }))

    expect(screen.getByRole('heading', { level: 1, name: 'Report storm damage' })).toHaveFocus()
    expect(screen.getByLabelText("What's damaged? (optional)")).toHaveValue('')

    await sendText('Second')
    await screen.findByRole('heading', { name: 'We got your report' })
    const [first, second] = mockedCreateReport.mock.calls.map(([input]) => input.clientSubmissionId)
    expect(first).not.toBe(second)
  })
})
