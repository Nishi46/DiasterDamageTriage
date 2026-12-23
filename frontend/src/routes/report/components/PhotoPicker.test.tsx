import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { PhotoTooLarge, type PreparedImage } from '../../../lib/image/prepareImage'
import { stubObjectUrls } from '../../../test/objectUrl'
import { PHOTO_FIELD_ID, PhotoPicker, type PhotoState, type PreparePhoto } from './PhotoPicker'
import { formatPhotoSize } from './photoSize'

const MAX = 10 * 1024 * 1024
const file = () => new File(['x'], 'IMG.jpg', { type: 'image/jpeg' })

function resized(sizeBytes = 412 * 1024): PreparedImage {
  return { kind: 'resized', blob: new Blob(['j'], { type: 'image/jpeg' }), fileName: 'photo.jpg', sizeBytes, exif: null }
}

function setup(prepare: PreparePhoto, props: { error?: string } = {}) {
  const onChange = vi.fn<(state: PhotoState) => void>()
  render(<PhotoPicker maxBytes={MAX} onChange={onChange} prepare={prepare} {...props} />)
  return { onChange }
}

describe('PhotoPicker', () => {
  beforeEach(() => {
    stubObjectUrls()
  })

  it('starts empty with the input reachable by its label', () => {
    setup(vi.fn())
    const input = screen.getByLabelText('Add a photo')
    expect(input).toHaveAttribute('type', 'file')
    expect(input).toHaveAttribute('accept', 'image/*')
    expect(input).toHaveAttribute('id', PHOTO_FIELD_ID)
    expect(screen.getByText('If your photo has a location saved in it, we may use it.')).toBeInTheDocument()
  })

  it('shows "Preparing photo…" while preparing, then the ready state', async () => {
    let finish: (value: PreparedImage) => void = () => undefined
    const prepare = vi.fn(() => new Promise<PreparedImage>((resolve) => (finish = resolve)))
    const { onChange } = setup(prepare)
    await userEvent.upload(screen.getByLabelText('Add a photo'), file())
    expect(screen.getByText('Preparing photo…')).toBeInTheDocument()
    expect(onChange).toHaveBeenLastCalledWith({ status: 'preparing' })

    finish(resized())
    expect(await screen.findByText('Photo added · 412 KB')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Your photo' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Change photo' })).toHaveAttribute('id', PHOTO_FIELD_ID)
    expect(prepare).toHaveBeenCalledWith(expect.any(File), { maxBytes: MAX })
  })

  it('says the photo will be processed after sending when the browser could not read it', async () => {
    setup(vi.fn(async () => ({ ...resized(), kind: 'original' as const })))
    await userEvent.upload(screen.getByLabelText('Add a photo'), file())
    expect(await screen.findByText('Photo added · it will be processed after sending.')).toBeInTheDocument()
  })

  it('says when the photo is too large to send', async () => {
    const { onChange } = setup(vi.fn(async () => Promise.reject(new PhotoTooLarge(11 * 1024 * 1024))))
    await userEvent.upload(screen.getByLabelText('Add a photo'), file())
    expect(await screen.findByText('This photo is too large to send (over 10 MB). Choose a different photo.')).toBeInTheDocument()
    expect(onChange).toHaveBeenLastCalledWith({ status: 'tooLarge' })
  })

  it('Remove clears the photo', async () => {
    const { onChange } = setup(vi.fn(async () => resized()))
    await userEvent.upload(screen.getByLabelText('Add a photo'), file())
    await userEvent.click(await screen.findByRole('button', { name: 'Remove' }))
    expect(screen.getByLabelText('Add a photo')).toBeInTheDocument()
    expect(onChange).toHaveBeenLastCalledWith({ status: 'empty' })
  })

  it('a newer choice wins over an older one still preparing', async () => {
    const resolvers: Array<(value: PreparedImage) => void> = []
    setup(vi.fn(() => new Promise<PreparedImage>((resolve) => resolvers.push(resolve))))
    const input = screen.getByLabelText('Add a photo')
    await userEvent.upload(input, file())
    await userEvent.upload(input, file())
    resolvers[1](resized(100 * 1024))
    resolvers[0](resized(999 * 1024))
    expect(await screen.findByText('Photo added · 100 KB')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Photo added · 999 KB')).not.toBeInTheDocument())
  })

  it('links a server error (415) to the field with aria-describedby and aria-invalid', () => {
    setup(vi.fn(), { error: "We couldn't read that photo. Choose a different one, or send without a photo." })
    const input = screen.getByLabelText('Add a photo')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input).toHaveAccessibleDescription(/We couldn't read that photo/)
  })

  it('formats sizes in KB, then MB', () => {
    expect(formatPhotoSize(412 * 1024)).toBe('412 KB')
    expect(formatPhotoSize(1.5 * 1024 * 1024)).toBe('1.5 MB')
  })
})
