import { RefreshCw } from 'lucide-react'
import type { Ref } from 'react'
import { Button } from '../ui/Button'
import { StatusLine } from '../ui/StatusLine'
import { useToast } from '../ui/useToast'
import styles from './WorkOrderBanners.module.css'

export interface ConflictBannerProps {
  conflict: boolean
  // The dispatcher's changed fields as labelled plain text (lib/workOrderForm copyText).
  copyText: string
  onReload: () => void
  reloadRef?: Ref<HTMLButtonElement>
}

// Someone else saved first (409 VERSION_CONFLICT). Nothing is replaced until the dispatcher chooses Reload, and they
// can copy what they typed first (design: Banners). Always mounted, so it's announced when it appears.
export function ConflictBanner({ conflict, copyText, onReload, reloadRef }: ConflictBannerProps) {
  const { show } = useToast()

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(copyText)
      show({ message: 'Copied' })
    } catch (error) {
      console.warn('Could not copy to the clipboard', error)
      show({ message: 'Couldn’t copy your changes. Select the text in each field and copy it.' })
    }
  }

  return (
    <div role="status">
      {conflict && (
        <StatusLine
          tone="warning"
          icon={RefreshCw}
          className={styles.banner}
          action={
            <>
              <Button variant="secondary" onClick={() => void copy()}>
                Copy my changes
              </Button>
              <Button variant="secondary" ref={reloadRef} onClick={onReload}>
                Reload
              </Button>
            </>
          }
        >
          Someone else changed this work order. Reloading replaces what you typed with their version.
        </StatusLine>
      )}
    </div>
  )
}
