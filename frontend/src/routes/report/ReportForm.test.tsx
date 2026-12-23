import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AppConfig } from '../../api/config'
import type { CreateReportOptions, ReportInput, ReportReceipt } from '../../api/reports'
import { ApiError } from '../../lib/api'
import type { PreparedImage } from '../../lib/image/prepareImage'
import { stubObjectUrls } from '../../test/objectUrl'
import { EMERGENCY_NOTICE_TEXT } from './components/EmergencyNotice'
import { ReportForm, type ReportFormProps } from './ReportForm'

vi.mock('./components/PinDropMap', () => ({
  default: ({ center }: { center: [number, number] }) => <div data-testid="pin-map" data-center={center.join(',')} />,
}))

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

const PHOTO: PreparedImage = {
  kind: 'resized',
  blob: new Blob(['jpeg'], { type: 'image/jpeg' }),
  fileName: 'photo.jpg',
  sizeBytes: 412 * 1024,
  exif: { latitude: 37.66, longitude: -121.87 },
}

type Send = (input: ReportInput, options: CreateReportOptions) => Promise<ReportReceipt>

function setup(send: Send, props: Partial<ReportFormProps> = {}) {
  const onSent = vi.fn()
  render(<ReportForm config={CONFIG} onSent={onSent} send={send} sleep={async () => undefined} prepare={async () => PHOTO} {...props} />)
  return { onSent, sendButton: () => screen.getByRole('button', { name: /Send report|Sending…|Try again/ }) }
}

const typeText = (value: string) => userEvent.type(screen.getByLabelText("What's damaged? (optional)"), value)
const addPhoto = async () => {
  await userEvent.upload(screen.getByLabelText('Add a photo'), new File(['x'], 'IMG.jpg', { type: 'image/jpeg' }))
  await screen.findByText('Photo added · 412 KB')
}

beforeEach(() => {
  stubObjectUrls()
})

describe('ReportForm', () => {
  it('shows the title, intro and the 911 notice, and keeps Send aria-disabled until there is a photo or text', async () => {
    const { sendButton } = setup(vi.fn())
    expect(screen.getByRole('heading', { level: 1, name: 'Report storm damage' })).toBeInTheDocument()
    expect(screen.getByText(EMERGENCY_NOTICE_TEXT)).toBeInTheDocument()
    expect(sendButton()).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByText('Add a photo or a description to send.')).toBeInTheDocument()
    await typeText('Tree down')
    expect(sendButton()).not.toHaveAttribute('aria-disabled')
  })

  it('a photo alone is enough to send', async () => {
    const { sendButton } = setup(vi.fn())
    await addPhoto()
    expect(sendButton()).not.toHaveAttribute('aria-disabled')
  })

  it('tapping Send with nothing filled in moves focus to the photo picker', async () => {
    const send = vi.fn()
    const { sendButton } = setup(send)
    await userEvent.click(sendButton())
    expect(screen.getByLabelText('Add a photo')).toHaveFocus()
    expect(send).not.toHaveBeenCalled()
  })

  it('text only: sends with location none and reports the receipt', async () => {
    const send = vi.fn<Send>(async () => RECEIPT)
    const { onSent, sendButton } = setup(send)
    await typeText('  Tree down on Main  ')
    await userEvent.click(sendButton())
    await waitFor(() => expect(onSent).toHaveBeenCalled())
    const [input] = send.mock.calls[0]
    expect(input).toMatchObject({ text: '  Tree down on Main  ', location: { kind: 'none' } })
    expect(input.photo).toBeUndefined()
    expect(onSent).toHaveBeenCalledWith({ receipt: RECEIPT, text: 'Tree down on Main', photo: undefined, chosen: { kind: 'none' } })
  })

  it('sends the prepared photo with the EXIF read from the original', async () => {
    const send = vi.fn<Send>(async () => RECEIPT)
    const { sendButton } = setup(send)
    await addPhoto()
    await userEvent.click(sendButton())
    await waitFor(() => expect(send).toHaveBeenCalled())
    expect(send.mock.calls[0][0]).toMatchObject({ photo: { blob: PHOTO.blob, fileName: 'photo.jpg' }, exif: PHOTO.exif })
  })

  it('while uploading a photo: "Sending photo… 60%", the button reads Sending… and controls are aria-disabled', async () => {
    let options: CreateReportOptions | undefined
    const send = vi.fn<Send>((_input, opts) => {
      options = opts
      return new Promise(() => undefined)
    })
    const { sendButton } = setup(send)
    await addPhoto()
    await userEvent.click(sendButton())
    act(() => options?.onProgress?.(0.6))
    expect(screen.getByText(/Sending photo…/)).toHaveTextContent('Sending photo… 60%')
    expect(sendButton()).toHaveTextContent('Sending…')
    expect(sendButton()).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByLabelText("What's damaged? (optional)")).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('button', { name: 'Remove' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('retrying: "Weak signal. Retrying (2 of 3)…"', async () => {
    let calls = 0
    const send = vi.fn<Send>(async () => {
      calls += 1
      if (calls <= 2) throw new ApiError('offline', 0)
      return new Promise(() => undefined)
    })
    const { sendButton } = setup(send)
    await typeText('Tree down')
    await userEvent.click(sendButton())
    expect(await screen.findByText('Weak signal. Retrying (2 of 3)…')).toBeInTheDocument()
  })

  it('network failure after the retries: "Couldn\'t send" with Try again, and Try again reuses the same id', async () => {
    const send = vi.fn<Send>(async () => Promise.reject(new ApiError('offline', 0)))
    const { sendButton } = setup(send)
    await typeText('Tree down')
    await userEvent.click(sendButton())
    expect(await screen.findByText("Couldn't send. Keep this page open and try again when you have signal.")).toBeInTheDocument()
    expect(screen.queryByText(/saved on this phone/)).not.toBeInTheDocument()
    expect(sendButton()).toHaveTextContent('Try again')

    send.mockResolvedValueOnce(RECEIPT)
    await userEvent.click(sendButton())
    await waitFor(() => expect(send).toHaveBeenCalledTimes(5))
    const ids = new Set(send.mock.calls.map(([input]) => input.clientSubmissionId))
    expect(ids.size).toBe(1)
  })

  it.each([
    [415, "We couldn't read that photo. Choose a different one, or send without a photo."],
    [413, 'That photo is too large (over 10 MB). Choose a different one.'],
  ])('%i lands on the photo field and in the error summary', async (status, copy) => {
    const send = vi.fn<Send>(async () => Promise.reject(new ApiError('nope', status)))
    const { sendButton } = setup(send)
    await addPhoto()
    await userEvent.click(sendButton())
    const summary = await screen.findByRole('region', { name: 'There is a problem' })
    expect(summary).toHaveFocus()
    expect(screen.getByRole('link', { name: copy })).toHaveAttribute('href', '#report-photo')
    expect(screen.getByRole('button', { name: 'Change photo' })).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: 'Change photo' })).toHaveAccessibleDescription(new RegExp(copy.slice(0, 20)))
  })

  it('OUTSIDE_SERVICE_AREA names the town and reopens the map at the town centre', async () => {
    const send = vi.fn<Send>(async () => Promise.reject(new ApiError('Outside', 422, { code: 'OUTSIDE_SERVICE_AREA' })))
    const { sendButton } = setup(send)
    await typeText('Tree down')
    await userEvent.click(sendButton())
    const copy = 'That spot is outside Pleasanton. This prototype only covers Pleasanton. Move the map to where the damage is.'
    expect(await screen.findByRole('link', { name: copy })).toBeInTheDocument()
    expect(await screen.findByTestId('pin-map')).toHaveAttribute('data-center', CONFIG.townCenter.join(','))
  })

  it("VALIDATION_ERROR shows the server's message on the field it names", async () => {
    const send = vi.fn<Send>(async () =>
      Promise.reject(
        new ApiError('Request validation failed.', 422, {
          code: 'VALIDATION_ERROR',
          details: [{ field: 'text', message: 'Add a photo or a description.' }],
        }),
      ),
    )
    const { sendButton } = setup(send)
    await typeText(' x')
    await userEvent.click(sendButton())
    expect(await screen.findByRole('link', { name: 'Add a photo or a description.' })).toHaveAttribute('href', '#report-text')
    expect(screen.getByLabelText("What's damaged? (optional)")).toHaveAttribute('aria-invalid', 'true')
  })

  it('a long rate limit says to wait and blocks Send until the time passes', async () => {
    const send = vi.fn<Send>(async () => Promise.reject(new ApiError('slow', 429, { retryAfterS: 120 })))
    const { sendButton } = setup(send)
    await typeText('Tree down')
    await userEvent.click(sendButton())
    expect(await screen.findByText('Too many reports from this connection. Try again in a few minutes.')).toBeInTheDocument()
    expect(sendButton()).toHaveAttribute('aria-disabled', 'true')
  })

  it('shows the "In this demo" aside', () => {
    setup(vi.fn())
    expect(screen.getByRole('complementary', { name: 'In this demo' })).toHaveTextContent('no real crew is sent')
  })
})
