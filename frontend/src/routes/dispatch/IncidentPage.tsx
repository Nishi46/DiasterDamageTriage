import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, LogOut } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type MouseEvent, type RefObject } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'
import { ConnectionIndicator } from '../../components/dispatch/ConnectionIndicator'
import { DispatchHeader } from '../../components/dispatch/DispatchHeader'
import { PausedBanner } from '../../components/dispatch/PausedBanner'
import { QueueBadge } from '../../components/dispatch/QueueBadge'
import { SplitDialog, UndoDialog } from '../../components/incidentDetail/ActionDialogs'
import { CloseDialog, ReopenDialog } from '../../components/incidentDetail/CloseDialog'
import { IncidentHistory } from '../../components/incidentDetail/IncidentHistory'
import { IncidentTitle } from '../../components/incidentDetail/IncidentTitle'
import { PageBanners } from '../../components/incidentDetail/PageBanners'
import { ReportList } from '../../components/incidentDetail/ReportList'
import { WorkOrderSlotMount } from '../../components/incidentDetail/WorkOrderSlotMount'
import { PriorityReasons } from '../../components/incidents/PriorityReasons'
import { Button } from '../../components/ui/Button'
import { StatusLine } from '../../components/ui/StatusLine'
import { ToastProvider } from '../../components/ui/Toast'
import { useIncidentActions, type IncidentAction } from '../../hooks/useIncidentActions'
import { INCIDENT_FALLBACK_POLL_MS } from '../../hooks/useIncidentData'
import { incidentDetailKey, useIncidentDetail } from '../../hooks/useIncidentDetail'
import { useIncidentStream } from '../../hooks/useIncidentStream'
import { useSession } from '../../hooks/useSession'
import { useSignOut } from '../../hooks/useSignOut'
import { ApiError, DEFAULT_ERROR_MESSAGE } from '../../lib/api'
import { useAppConfig } from '../../lib/config/AppConfigProvider'
import { reconcileSelection } from '../../lib/detailChanges'
import { incidentPath } from '../../lib/evidence'
import type { IncidentDetail, IncidentEvent } from '../../types/incident'
import styles from './IncidentPage.module.css'

type DialogState = { kind: 'split' } | { kind: 'undo'; event: IncidentEvent } | { kind: 'close' } | { kind: 'reopen' }

interface RedirectState {
  redirectedFrom?: string
}

interface ScreenState {
  selected: Set<string>
  dialog: DialogState | null
  conflict: boolean
  focusReloadKey: number
  dropped: number
}

const EMPTY: ScreenState = { selected: new Set(), dialog: null, conflict: false, focusReloadKey: 0, dropped: 0 }

function Skeleton() {
  return (
    <div className={styles.skeleton} aria-hidden="true">
      <div className={styles.skeletonTitle}>
        <span className={`${styles.bone} ${styles.boneBadge}`} />
        <span className={styles.skeletonLines}>
          <span className={`${styles.bone} ${styles.boneLine}`} />
          <span className={`${styles.bone} ${styles.boneShort}`} />
        </span>
      </div>
      <span className={`${styles.bone} ${styles.boneBlock}`} />
      {[0, 1].map((card) => (
        <div key={card} className={styles.skeletonCard}>
          <span className={`${styles.bone} ${styles.bonePhoto}`} />
          <span className={styles.skeletonLines}>
            <span className={`${styles.bone} ${styles.boneLine}`} />
            <span className={`${styles.bone} ${styles.boneLine}`} />
            <span className={`${styles.bone} ${styles.boneShort}`} />
          </span>
        </div>
      ))}
      {[0, 1, 2].map((row) => (
        <span key={row} className={`${styles.bone} ${styles.boneLine}`} />
      ))}
    </div>
  )
}

function NotFound() {
  return (
    <div className={styles.notFound}>
      <h1 className={styles.notFoundTitle}>This incident doesn’t exist</h1>
      <p>It may have been removed, or the link is wrong.</p>
      <Link className={styles.primaryLink} to="/dispatch">
        Back to map
      </Link>
    </div>
  )
}

interface IncidentViewProps {
  detail: IncidentDetail
  state: ScreenState
  setState: (update: (state: ScreenState) => ScreenState) => void
  redirected: boolean
  stale: boolean
  onReload: () => void
  // The control the last click (or Enter/Space) landed on: the opener a dialog returns focus to.
  activated: RefObject<HTMLElement | null>
}

// Safari and Firefox don't focus a button on click, so `document.activeElement` can't name a dialog's opener.
function activatedControl(event: MouseEvent): HTMLElement | null {
  return event.target instanceof Element ? event.target.closest<HTMLElement>('button, a[href]') : null
}

// Everything that needs a loaded incident: the actions hook takes its ID and version.
function IncidentView({ detail, state, setState, redirected, stale, onReload, activated }: IncidentViewProps) {
  const onConflict = useCallback(
    () => setState((s) => ({ ...s, dialog: null, conflict: true, focusReloadKey: s.focusReloadKey + 1 })),
    [setState],
  )
  // After a close or reopen, the refetch swaps Close incident for Reopen (or back): focus the new one once a newer
  // version is on screen, or the h1 if it's missing, rather than leaving focus on a replaced button or <body>.
  const statusButton = useRef<HTMLButtonElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const statusFocusFrom = useRef<number | null>(null)
  const version = detail.version
  useEffect(() => {
    if (statusFocusFrom.current === null || statusFocusFrom.current === version) return
    statusFocusFrom.current = null
    ;(statusButton.current ?? heading.current)?.focus()
  }, [version])
  const onSuccess = useCallback(
    (action: IncidentAction) => {
      if (action === 'close' || action === 'reopen') statusFocusFrom.current = version
      setState((s) => ({ ...s, dialog: null, selected: new Set(), dropped: 0 }))
    },
    [setState, version],
  )
  const actions = useIncidentActions({ detail, onConflict, onSuccess })
  const { clearError } = actions

  const opener = useRef<HTMLElement | null>(null)
  const openDialog = (dialog: DialogState) => {
    opener.current = activated.current
    clearError()
    setState((s) => ({ ...s, dialog }))
  }
  const closeDialog = () => setState((s) => ({ ...s, dialog: null }))
  const toggle = (reportId: string) =>
    setState((s) => {
      const selected = new Set(s.selected)
      if (selected.has(reportId)) selected.delete(reportId)
      else selected.add(reportId)
      return { ...s, selected, dropped: 0 }
    })
  const undo = (event: IncidentEvent) => openDialog({ kind: 'undo', event })
  const selectedIds = detail.reports.filter((r) => state.selected.has(r.id)).map((r) => r.id)
  const toolbarShown = detail.status === 'open' && detail.reports.length > 1 && selectedIds.length > 0
  const dialog = state.dialog

  return (
    <>
      <PageBanners
        detail={detail}
        conflict={state.conflict}
        redirected={redirected}
        focusReloadKey={state.focusReloadKey}
        onReload={onReload}
        onReopen={() => openDialog({ kind: 'reopen' })}
      />
      <div className={[styles.content, stale ? styles.stale : '', toolbarShown ? styles.withToolbar : ''].join(' ')}>
        <IncidentTitle
          detail={detail}
          onCloseIncident={() => openDialog({ kind: 'close' })}
          onReopen={() => openDialog({ kind: 'reopen' })}
          statusButtonRef={statusButton}
          headingRef={heading}
        />
        <div className={styles.columns}>
          <div className={styles.left}>
            <section className={styles.reasons} aria-labelledby="incident-reasons-heading">
              <h2 id="incident-reasons-heading" className={styles.sectionTitle}>
                Why it ranks here
              </h2>
              <PriorityReasons
                priority={detail.priority}
                reasons={detail.priorityReasons}
                capped={detail.priorityCapped}
                unrankedText="Not ranked yet — this incident has no damage type."
              />
            </section>
            <ReportList
              detail={detail}
              selected={state.selected}
              droppedCount={state.dropped}
              onToggle={toggle}
              onClear={() => setState((s) => ({ ...s, selected: new Set(), dropped: 0 }))}
              onSplit={() => openDialog({ kind: 'split' })}
              onUndo={undo}
            />
          </div>
          <div className={styles.right} role="region" aria-label="Work order and history" tabIndex={0}>
            <WorkOrderSlotMount incident={detail} primaryDemoted={toolbarShown} />
            <IncidentHistory detail={detail} onUndo={undo} />
          </div>
        </div>
      </div>

      {dialog?.kind === 'split' && (
        <SplitDialog
          detail={detail}
          reportIds={selectedIds}
          sending={actions.pending === 'split'}
          error={actions.error}
          onConfirm={() => void actions.split(selectedIds)}
          onCancel={closeDialog}
          opener={opener}
        />
      )}
      {dialog?.kind === 'undo' && (
        <UndoDialog
          detail={detail}
          event={dialog.event}
          sending={actions.pending === 'undo'}
          error={actions.error}
          onConfirm={() => void actions.undo(dialog.event.id)}
          onCancel={closeDialog}
          opener={opener}
        />
      )}
      {dialog?.kind === 'close' && (
        <CloseDialog
          sending={actions.pending === 'close'}
          error={actions.error}
          onConfirm={(choice) => void actions.close(choice)}
          onCancel={closeDialog}
          opener={opener}
        />
      )}
      {dialog?.kind === 'reopen' && (
        <ReopenDialog
          sending={actions.pending === 'reopen'}
          error={actions.error}
          onConfirm={() => void actions.reopen()}
          onCancel={closeDialog}
          opener={opener}
        />
      )}
    </>
  )
}

// `/dispatch/incident?id=` (Feature 7): one incident's reports, evidence and history, with split, undo, close and
// reopen. While reports are selected, a dialog is open or the conflict banner shows, nothing swaps the data:
// stream changes are checked by version, and only a new version raises the conflict banner.
export default function IncidentPage() {
  const config = useAppConfig()
  const townName = config.status === 'ready' ? config.config.townName : null
  const session = useSession()
  const signOut = useSignOut()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const id = params.get('id') ?? ''
  const redirectedFrom = (location.state as RedirectState | null)?.redirectedFrom ?? null

  const [state, setStateRaw] = useState<ScreenState>(EMPTY)
  const [stateFor, setStateFor] = useState(id)
  // Another incident (a history link, the redirect): start clean. Adjusting while rendering avoids a stale frame.
  if (stateFor !== id) {
    setStateFor(id)
    setStateRaw(EMPTY)
  }
  const setState = useCallback((update: (s: ScreenState) => ScreenState) => setStateRaw(update), [])
  const activated = useRef<HTMLElement | null>(null)
  const held = state.selected.size > 0 || state.dialog !== null || state.conflict

  const heldRef = useRef(held)
  useEffect(() => {
    heldRef.current = held
  }, [held])

  const stream = useIncidentStream({
    onChange: (ids) => {
      if (ids !== 'all' && !ids.has(id)) return
      if (!heldRef.current) {
        void queryClient.invalidateQueries({ queryKey: incidentDetailKey(id) })
        return
      }
      checkHeldChange()
        .then((outcome) => {
          if (outcome === 'conflict') setState((s) => ({ ...s, conflict: true }))
        })
        .catch((error: unknown) => console.warn('Could not check the incident for changes', error))
    },
  })
  const { query, checkHeldChange } = useIncidentDetail(id, {
    held,
    pollMs: stream.state === 'offline' ? INCIDENT_FALLBACK_POLL_MS : false,
  })
  const data = query.data

  // A merged incident answers with its survivor: seed the survivor's cache entry (so the redirect costs no second
  // request) and replace the URL, keeping where we came from for the banner.
  const redirectTo = data && data.id !== id ? data : null
  useEffect(() => {
    if (!redirectTo) return
    queryClient.setQueryData(incidentDetailKey(redirectTo.id), redirectTo)
    navigate(incidentPath(redirectTo.id), {
      replace: true,
      state: { redirectedFrom: redirectTo.redirectedFrom ?? id } satisfies RedirectState,
    })
  }, [redirectTo, id, navigate, queryClient])

  const reload = async () => {
    const result = await query.refetch()
    const next = result.data
    setState((s) => {
      if (!next || next.id !== id) return { ...s, conflict: false }
      const { kept, dropped } = reconcileSelection(s.selected, next)
      return { ...s, conflict: false, selected: kept, dropped }
    })
  }

  const notFound = query.error instanceof ApiError && query.error.status === 404 && !data
  const detail = data && !redirectTo ? data : null
  const errorMessage = query.isError && !notFound ? (query.error?.message ?? DEFAULT_ERROR_MESSAGE) : null

  let body
  if (notFound) body = <NotFound />
  else if (detail)
    body = (
      <IncidentView
        detail={detail}
        state={state}
        setState={setState}
        redirected={redirectedFrom !== null}
        stale={errorMessage !== null}
        onReload={() => void reload()}
        activated={activated}
      />
    )
  else if (!errorMessage) body = <Skeleton />

  return (
    <ToastProvider>
      <div className={styles.page}>
        <DispatchHeader
          title={townName ? `Damage Triage · ${townName}` : 'Damage Triage'}
          connection={
            <ConnectionIndicator
              state={stream.state}
              lastDataAt={query.dataUpdatedAt || null}
              onReconnect={stream.reconnect}
            />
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
        <main
          className={styles.main}
          aria-busy={query.isPending && !query.isError}
          onClickCapture={(event) => {
            activated.current = activatedControl(event)
          }}
        >
          <div className={styles.inner}>
            {!notFound && (
              <Link className={styles.back} to="/dispatch">
                <ArrowLeft className={styles.backIcon} aria-hidden="true" focusable="false" />
                Back to map
              </Link>
            )}
            {errorMessage && (
              <StatusLine
                tone="danger"
                className={styles.error}
                action={
                  <Button variant="secondary" onClick={() => void query.refetch()}>
                    Retry
                  </Button>
                }
              >
                {errorMessage}
              </StatusLine>
            )}
            {body}
          </div>
          <p className={styles.footer}>
            {townName
              ? `Demo dispatcher screen · made-up reports · not operated by ${townName}`
              : 'Demo dispatcher screen · made-up reports'}
          </p>
        </main>
      </div>
    </ToastProvider>
  )
}
