import { Camera, CircleAlert, ImageUp } from 'lucide-react'
import { useRef, useState, type ChangeEvent } from 'react'
import { Button } from '../../../components/ui/Button'
import { Spinner } from '../../../components/ui/Spinner'
import { prepareImage, type PreparedImage } from '../../../lib/image/prepareImage'
import { BlobImage } from './BlobImage'
import { formatPhotoSize } from './photoSize'
import styles from './PhotoPicker.module.css'

// The id the send bar and the error summary focus. It sits on whichever control is showing.
export const PHOTO_FIELD_ID = 'report-photo'

export type PhotoState =
  | { status: 'empty' }
  | { status: 'preparing' }
  | { status: 'ready'; photo: PreparedImage }
  | { status: 'tooLarge' }

export type PreparePhoto = (file: File, options: { maxBytes: number }) => Promise<PreparedImage>

export interface PhotoPickerProps {
  maxBytes: number
  onChange: (state: PhotoState) => void
  // A server error (415, 413) shown in place.
  error?: string
  locked?: boolean
  prepare?: PreparePhoto
}

function megabytes(bytes: number): string {
  return `${Math.round(bytes / (1024 * 1024))} MB`
}

export function PhotoPicker({ maxBytes, onChange, error, locked = false, prepare = prepareImage }: PhotoPickerProps) {
  const [state, setState] = useState<PhotoState>({ status: 'empty' })
  const fileInput = useRef<HTMLInputElement | null>(null)
  // A newer choice wins over a slower, older one still preparing.
  const choice = useRef(0)

  const update = (next: PhotoState) => {
    setState(next)
    onChange(next)
  }

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    // Clear the input so choosing the same file again still fires change.
    event.target.value = ''
    if (!file || locked) return
    const id = ++choice.current
    update({ status: 'preparing' })
    try {
      const photo = await prepare(file, { maxBytes })
      if (id === choice.current) update({ status: 'ready', photo })
    } catch {
      // prepareImage falls back to the original for every other failure, so this is PhotoTooLarge.
      if (id === choice.current) update({ status: 'tooLarge' })
    }
  }

  const remove = () => {
    choice.current += 1
    update({ status: 'empty' })
  }

  const errorId = `${PHOTO_FIELD_ID}-error`
  const describedBy = [`${PHOTO_FIELD_ID}-hint`, error ? errorId : null].filter(Boolean).join(' ')
  const ready = state.status === 'ready'

  const input = (
    <input
      ref={fileInput}
      id={ready ? undefined : PHOTO_FIELD_ID}
      className="visually-hidden"
      type="file"
      accept="image/*"
      onChange={handleFile}
      onClick={(event) => {
        if (locked) event.preventDefault()
      }}
      aria-disabled={locked || undefined}
      aria-invalid={error && !ready ? true : undefined}
      aria-describedby={ready ? undefined : describedBy}
      tabIndex={ready ? -1 : undefined}
      aria-hidden={ready || undefined}
    />
  )

  return (
    <div className={styles.field}>
      <h2 className={styles.label}>
        Photo <span className={styles.optional}>(optional)</span>
      </h2>

      {ready ? (
        <div className={styles.ready}>
          {input}
          <BlobImage blob={state.photo.blob} alt="Your photo" className={styles.thumbnail} />
          <p className={`${styles.caption} tabular-nums`}>
            {state.photo.kind === 'original' ? (
              <>
                <ImageUp className={styles.inlineIcon} aria-hidden="true" focusable="false" />
                Photo added · it will be processed after sending.
              </>
            ) : (
              `Photo added · ${formatPhotoSize(state.photo.sizeBytes)}`
            )}
          </p>
          <div className={styles.actions}>
            <Button
              id={PHOTO_FIELD_ID}
              variant="text"
              ariaDisabled={locked}
              aria-invalid={error ? true : undefined}
              aria-describedby={describedBy}
              onClick={() => fileInput.current?.click()}
            >
              Change photo
            </Button>
            <Button variant="text" ariaDisabled={locked} onClick={remove}>
              Remove
            </Button>
          </div>
        </div>
      ) : (
        <label className={[styles.box, error ? styles.invalid : '', locked ? styles.locked : ''].filter(Boolean).join(' ')}>
          {input}
          {state.status === 'preparing' ? (
            <Spinner label="Preparing photo…" />
          ) : (
            <span className={styles.boxText}>
              <Camera className={styles.boxIcon} aria-hidden="true" focusable="false" />
              Add a photo
            </span>
          )}
        </label>
      )}

      {state.status === 'tooLarge' && (
        <p className={styles.danger}>
          <CircleAlert className={styles.inlineIcon} aria-hidden="true" focusable="false" />
          This photo is too large to send (over {megabytes(maxBytes)}). Choose a different photo.
        </p>
      )}
      {error && (
        <p id={errorId} className={styles.danger}>
          <CircleAlert className={styles.inlineIcon} aria-hidden="true" focusable="false" />
          {error}
        </p>
      )}
      <p id={`${PHOTO_FIELD_ID}-hint`} className={styles.hint}>
        If your photo has a location saved in it, we may use it.
      </p>
    </div>
  )
}
