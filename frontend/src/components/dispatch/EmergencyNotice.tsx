import { Phone, Siren } from 'lucide-react'
import styles from './EmergencyNotice.module.css'

// The dispatcher 911 banner (incident page, work order page), shown while any active report's extraction says
// people may be in danger. The same pattern as the report form's flagged banner. role="alert" announces it once
// when it mounts; its text never changes, so a refetch doesn't announce it again. It can't be dismissed and
// dispatches nothing (CLAUDE.md: the only emergency element is telling people to call 911).
export function EmergencyNotice() {
  return (
    <div role="alert" className={styles.banner}>
      <div className={styles.text}>
        <p className={styles.lead}>
          <Siren className={styles.icon} aria-hidden="true" focusable="false" />
          <span>A report says people may be in danger. Call 911 if anyone is at risk.</span>
        </p>
        <p className={styles.provenance}>This was read from the report by a model. It doesn&apos;t change the priority.</p>
      </div>
      <a className={styles.call} href="tel:911">
        <Phone className={styles.icon} aria-hidden="true" focusable="false" />
        Call 911
      </a>
    </div>
  )
}
