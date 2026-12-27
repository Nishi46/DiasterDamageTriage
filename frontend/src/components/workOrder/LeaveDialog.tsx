import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import styles from './WorkOrderDialogs.module.css'

// Leaving the page with unsaved changes (design: Decision bar). Stay is the primary: the safe choice is the easy one.
// Closing the tab uses the browser's own prompt instead.
export function LeaveDialog({ onStay, onLeave }: { onStay: () => void; onLeave: () => void }) {
  return (
    <Dialog
      title="Leave without saving?"
      onClose={onStay}
      footer={
        <>
          <Button variant="secondary" onClick={onLeave}>
            Leave
          </Button>
          <Button variant="primary" onClick={onStay}>
            Stay
          </Button>
        </>
      }
    >
      <p className={styles.hint}>Your changes to this draft will be lost.</p>
    </Dialog>
  )
}
