import { useEffect, useRef } from 'react'

export interface BlobImageProps {
  blob: Blob
  alt: string
  className?: string
}

// Creates the object URL in an effect and sets it on the element directly, so each URL is revoked exactly once,
// including under StrictMode's double effects.
export function BlobImage({ blob, alt, className }: BlobImageProps) {
  const ref = useRef<HTMLImageElement>(null)

  useEffect(() => {
    const img = ref.current
    if (!img || typeof URL.createObjectURL !== 'function') return
    const url = URL.createObjectURL(blob)
    img.src = url
    return () => URL.revokeObjectURL(url)
  }, [blob])

  return <img ref={ref} alt={alt} className={className} />
}
