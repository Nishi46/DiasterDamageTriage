import type { PriorityReason } from '../../types/incident'
import styles from './PriorityReasons.module.css'

export interface PriorityReasonsProps {
  priority: number | null
  reasons: readonly PriorityReason[]
  capped: boolean
  unrankedText?: string
}

// "Why it ranks here": every reason with right-aligned points, a rule and the total. Shared by the map's preview
// card and the incident page. Informational reasons (0 points, D11) show "0" in secondary, never "+0".
export function PriorityReasons({ priority, reasons, capped, unrankedText = 'Not ranked yet.' }: PriorityReasonsProps) {
  if (priority === null) return <p className={styles.unranked}>{unrankedText}</p>
  const sum = reasons.reduce((total, reason) => total + reason.points, 0)
  return (
    <table className={styles.reasons}>
      <tbody>
        {reasons.map((reason) => (
          <tr key={reason.code}>
            <th scope="row" className={styles.reasonLabel}>
              {reason.label}
            </th>
            <td className={[styles.points, reason.points === 0 ? styles.informational : ''].filter(Boolean).join(' ')}>
              {reason.points > 0 ? `+${reason.points}` : String(reason.points)}
            </td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr className={styles.totalRow}>
          <th scope="row" className={styles.reasonLabel}>
            Priority
          </th>
          <td className={styles.points}>{capped ? `${priority} (capped from ${sum})` : String(priority)}</td>
        </tr>
      </tfoot>
    </table>
  )
}
