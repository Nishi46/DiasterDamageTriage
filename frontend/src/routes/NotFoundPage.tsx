import { Link } from 'react-router'
import styles from './NotFoundPage.module.css'

export default function NotFoundPage() {
  return (
    <main className={styles.page}>
      <h1 className={styles.title}>Page not found</h1>
      <p className={styles.text}>There&apos;s nothing at this address.</p>
      <p className={styles.text}>
        <Link to="/report">Report storm damage</Link>
      </p>
    </main>
  )
}
