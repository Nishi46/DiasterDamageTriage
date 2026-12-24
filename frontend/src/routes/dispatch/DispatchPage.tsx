import { useQueryClient } from '@tanstack/react-query'
import { LogOut } from 'lucide-react'
import { useCallback, useRef, useState, type KeyboardEvent } from 'react'
import { useNavigate } from 'react-router'
import { logout } from '../../api/auth'
import { ConnectionIndicator } from '../../components/dispatch/ConnectionIndicator'
import { DispatchHeader } from '../../components/dispatch/DispatchHeader'
import { PausedBanner } from '../../components/dispatch/PausedBanner'
import { QueueBadge } from '../../components/dispatch/QueueBadge'
import { HeldPill, QuietUpdates } from '../../components/incidents/HeldPill'
import { IncidentListPanel } from '../../components/incidents/IncidentListPanel'
import type { SelectionOrigin } from '../../components/incidents/IncidentList'
import { IncidentPreview, type PreviewContent } from '../../components/incidents/IncidentPreview'
import { IncidentMap } from '../../components/map/IncidentMap'
import { Button } from '../../components/ui/Button'
import { useHeldList } from '../../hooks/useHeldList'
import { INCIDENT_FALLBACK_POLL_MS, useIncidentData } from '../../hooks/useIncidentData'
import { useIncidentStream } from '../../hooks/useIncidentStream'
import { forgetSession, useSession } from '../../hooks/useSession'
import { useAppConfig } from '../../lib/config/AppConfigProvider'
import { DEFAULT_FILTER, describeFilter } from '../../lib/incidentFilter'
import styles from './DispatchPage.module.css'

interface Selection {
  id: string
  origin: SelectionOrigin
}

// `/dispatch` (plan task 56): the header with the connection and queue badges, the paused banner, the list column
// (held while the dispatcher uses it) and the map with a floating preview card. The stream drives refreshes; the
// queries poll only while it is offline. The announcer, filters and the mobile menu are still to come.
export default function DispatchPage() {
  const config = useAppConfig()
  const townName = config.status === 'ready' ? config.config.townName : null
  const session = useSession()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  // Task 43 makes this changeable (and task 34 reads it from the URL).
  const filter = DEFAULT_FILTER
  const stream = useIncidentStream()
  const { list, map } = useIncidentData(filter, {
    pollMs: stream.state === 'offline' ? INCIDENT_FALLBACK_POLL_MS : false,
  })

  const [selection, setSelection] = useState<Selection | null>(null)
  const [goneOrigin, setGoneOrigin] = useState<SelectionOrigin | null>(null)
  const listRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<HTMLElement>(null)

  // The map, the header and the banner always show the latest data; only the list's rows are held.
  const held = useHeldList(list.items, {
    selectedId: selection?.id ?? null,
    resetKey: `${JSON.stringify(filter)}|${list.pageCount}`,
  })
  const holdList = held.listRef
  const attachList = useCallback(
    (element: HTMLDivElement | null) => {
      listRef.current = element
      holdList(element)
    },
    [holdList],
  )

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
      <DispatchHeader
        title={townName ? `Damage Triage · ${townName}` : 'Damage Triage'}
        connection={
          <ConnectionIndicator state={stream.state} lastDataAt={list.lastSuccessAt} onReconnect={stream.reconnect} />
        }
        queue={<QueueBadge stats={stream.queueStats} offline={stream.state === 'offline'} />}
        user={
          <>
            {session.data && <span className={styles.userName}>{session.data.displayName}</span>}
            <Button variant="text" icon={LogOut} onClick={() => void signOut()}>
              Sign out
            </Button>
          </>
        }
      />
      <PausedBanner stats={stream.queueStats} />

      <main className={styles.body}>
        <h1 className="visually-hidden">Incidents</h1>
        <section className={styles.panel} aria-label="Ranked incidents">
          <p className={styles.filters}>Filters: {describeFilter(filter)}</p>
          <IncidentListPanel
            status={list.status}
            items={held.items}
            tags={held.tags}
            listTop={
              <>
                <HeldPill pill={held.pill} onShow={held.apply} />
                <QuietUpdates text={held.quietLine} />
              </>
            }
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
            listRef={attachList}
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
