import { useQueryClient } from '@tanstack/react-query'
import { LogOut } from 'lucide-react'
import { useRef, useState, type KeyboardEvent } from 'react'
import { useNavigate } from 'react-router'
import { logout } from '../../api/auth'
import { IncidentListPanel } from '../../components/incidents/IncidentListPanel'
import type { SelectionOrigin } from '../../components/incidents/IncidentList'
import { IncidentPreview, type PreviewContent } from '../../components/incidents/IncidentPreview'
import { IncidentMap } from '../../components/map/IncidentMap'
import { Button } from '../../components/ui/Button'
import { useIncidentData } from '../../hooks/useIncidentData'
import { forgetSession, useSession } from '../../hooks/useSession'
import { useAppConfig } from '../../lib/config/AppConfigProvider'
import { DEFAULT_FILTER, describeFilter } from '../../lib/incidentFilter'
import styles from './DispatchPage.module.css'

interface Selection {
  id: string
  origin: SelectionOrigin
}

// Week-1 layout of `/dispatch` (plan task 56): a simple header, the list column and the map with a floating
// preview card. Held updates, the announcer, the header badges and the mobile menu arrive in week 2.
export default function DispatchPage() {
  const config = useAppConfig()
  const townName = config.status === 'ready' ? config.config.townName : null
  const session = useSession()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  // Task 43 makes this changeable (and task 34 reads it from the URL).
  const filter = DEFAULT_FILTER
  const { list, map } = useIncidentData(filter)

  const [selection, setSelection] = useState<Selection | null>(null)
  const [goneOrigin, setGoneOrigin] = useState<SelectionOrigin | null>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<HTMLElement>(null)

  const selectedItem = selection ? list.items.find((item) => item.id === selection.id) : undefined
  const selectedPoint = selection ? map.points.find((point) => point.id === selection.id) : undefined

  // The selected incident left both the list and the map on a refresh (merged, closed, filtered out): clear the
  // selection and say so on the card. Adjusting state while rendering avoids a frame with a stale selection.
  const dataSettled = list.status === 'ready' && map.status === 'ready'
  if (selection && dataSettled && !selectedItem && !selectedPoint) {
    setGoneOrigin(selection.origin)
    setSelection(null)
  }

  const select = (id: string, origin: SelectionOrigin) => {
    setGoneOrigin(null)
    setSelection({ id, origin })
  }

  const closePreview = () => {
    const origin = selection?.origin ?? goneOrigin
    setSelection(null)
    setGoneOrigin(null)
    if (origin === 'map') mapRef.current?.focus()
    else listRef.current?.focus()
  }

  let preview: PreviewContent | null = null
  if (selectedItem) preview = { kind: 'item', item: selectedItem }
  else if (selectedPoint) preview = { kind: 'point', point: selectedPoint }
  else if (goneOrigin) preview = { kind: 'gone' }

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape' && preview) {
      event.preventDefault()
      closePreview()
    }
  }

  const signOut = async () => {
    try {
      await logout()
    } catch (error) {
      // Logging out never blocks leaving: the cookie expires on its own, and login replaces it.
      console.warn('Sign-out request failed; leaving anyway', error)
    }
    forgetSession()
    queryClient.clear()
    navigate('/dispatch/login', { replace: true })
  }

  return (
    <div className={styles.page} onKeyDown={handleKeyDown}>
      <header className={styles.header}>
        <p className={styles.title}>{townName ? `Damage Triage · ${townName}` : 'Damage Triage'}</p>
        <div className={styles.user}>
          {session.data && <span className={styles.userName}>{session.data.displayName}</span>}
          <Button variant="text" icon={LogOut} onClick={() => void signOut()}>
            Sign out
          </Button>
        </div>
      </header>

      <main className={styles.body}>
        <h1 className="visually-hidden">Incidents</h1>
        <section className={styles.panel} aria-label="Ranked incidents">
          <p className={styles.filters}>Filters: {describeFilter(filter)}</p>
          <IncidentListPanel
            status={list.status}
            items={list.items}
            total={list.total}
            hasMore={list.hasMore}
            loadingMore={list.loadingMore}
            onShowMore={list.showMore}
            errorMessage={list.errorMessage}
            onRetry={list.retry}
            lastSuccessAt={list.lastSuccessAt}
            selectedId={selection?.id ?? null}
            selectionOrigin={selection?.origin ?? null}
            onSelect={(id) => select(id, 'list')}
            listRef={listRef}
          />
          <p className={styles.footer}>
            {townName
              ? `Demo dispatcher screen · made-up reports · not operated by ${townName}`
              : 'Demo dispatcher screen · made-up reports'}
          </p>
        </section>

        <div className={styles.mapArea}>
          <IncidentMap
            bbox={config.status === 'ready' ? config.config.townBbox : null}
            status={map.status}
            points={map.points}
            truncated={map.truncated}
            listTotal={list.total}
            selectedId={selection?.id ?? null}
            selectionOrigin={selection?.origin ?? null}
            onSelect={(id) => select(id, 'map')}
            regionRef={mapRef}
          />
          {preview && <IncidentPreview content={preview} onClose={closePreview} />}
        </div>
      </main>
    </div>
  )
}
