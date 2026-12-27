import { FileText, Sparkles } from 'lucide-react'
import type { DescriptionSource } from '../../types/workOrder'
import styles from './SourceBadge.module.css'

const TEXT: Record<DescriptionSource, string> = {
  llm: 'AI-drafted — check before approving',
  template: 'Template — AI drafting unavailable',
}

// Beside the Description label (design: Source badge). The AI one is amber because it asks for a check; the template
// one is informational. Text and icon carry the meaning, never the colour alone.
export function SourceBadge({ source, edited }: { source: DescriptionSource; edited: boolean }) {
  const Icon = source === 'llm' ? Sparkles : FileText
  return (
    <span className={`${styles.chip} ${styles[source]}`} data-source={source}>
      <Icon className={styles.icon} aria-hidden="true" focusable="false" />
      <span>{edited ? `${TEXT[source]} · edited` : TEXT[source]}</span>
    </span>
  )
}

export const EDITED_DESCRIPTION = 'You changed this. Refreshing the draft keeps your version.'

// After a field's label when the server lists it in `edited_fields`. The input points at `descriptionId` with
// aria-describedby, so screen readers hear what "Edited" means.
export function EditedChip({ descriptionId }: { descriptionId: string }) {
  return (
    <>
      <span className={`${styles.chip} ${styles.edited}`}>Edited</span>
      <span id={descriptionId} className="visually-hidden">
        {EDITED_DESCRIPTION}
      </span>
    </>
  )
}
