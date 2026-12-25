import { ImageOff } from 'lucide-react'
import { useState } from 'react'
import styles from './ReportPhoto.module.css'

export interface ReportPhotoProps {
  url: string
  alt: string
}

// A report's photo, 4:3, through the authenticated photo endpoint. Clicking opens it full size in a new tab (the
// full-screen viewer was cut). Any load failure shows "Photo unavailable" (D14 cut the separate retry state).
export function ReportPhoto({ url, alt }: ReportPhotoProps) {
  const [failed, setFailed] = useState(false)

  if (failed) {
    return (
      <div className={`${styles.frame} ${styles.missing}`}>
        <ImageOff className={styles.icon} aria-hidden="true" focusable="false" />
        <span>Photo unavailable</span>
      </div>
    )
  }

  return (
    <a className={styles.frame} href={url} target="_blank" rel="noopener noreferrer">
      <img className={styles.image} src={url} alt={alt} loading="lazy" onError={() => setFailed(true)} />
    </a>
  )
}
