import { ArrowLeft, LogOut } from 'lucide-react'
import { useEffect, useRef, useState, type FocusEvent, type MouseEvent, type RefObject } from 'react'
import { Link, useBlocker, useSearchParams } from 'react-router'
import { ConnectionIndicator } from '../../components/dispatch/ConnectionIndicator'
import { DispatchHeader } from '../../components/dispatch/DispatchHeader'
import { EmergencyNotice } from '../../components/dispatch/EmergencyNotice'
import { PausedBanner } from '../../components/dispatch/PausedBanner'
import { QueueBadge } from '../../components/dispatch/QueueBadge'
import { Button } from '../../components/ui/Button'
import { StatusLine } from '../../components/ui/StatusLine'
import { ToastProvider } from '../../components/ui/Toast'
import { useToast } from '../../components/ui/useToast'
import { ApproveDialog } from '../../components/workOrder/ApproveDialog'
import { ConflictBanner } from '../../components/workOrder/ConflictBanner'
import { DecidedSummary } from '../../components/workOrder/DecidedSummary'
import { DecisionBar } from '../../components/workOrder/DecisionBar'
import { FactsPanel } from '../../components/workOrder/FactsPanel'
import { LeaveDialog } from '../../components/workOrder/LeaveDialog'
import { RejectDialog } from '../../components/workOrder/RejectDialog'
import { StaleBanner } from '../../components/workOrder/StaleBanner'
import { WorkOrderForm } from '../../components/workOrder/WorkOrderForm'
import { useSession } from '../../hooks/useSession'
import { useSignOut } from '../../hooks/useSignOut'
import { useWorkOrder, type ActionFailure } from '../../hooks/useWorkOrder'
import { useWorkOrderStream } from '../../hooks/useWorkOrderStream'
import { ApiError, DEFAULT_ERROR_MESSAGE } from '../../lib/api'
import { useAppConfig } from '../../lib/config/AppConfigProvider'
import { incidentPath } from '../../lib/evidence'
import {
  approveBlockReason,
  copyText,
  crewLabel,
  dirtyFields,
  fieldErrors,
  formReducer,
  initialForm,
  refreshBlockReason,
  refreshToast,
  saveBlockReason,
  updatePayload,
  valuesFrom,
  type FormField,
  type FormState,
  type FormValues,
} from '../../lib/workOrderForm'
import { staleKind } from '../../lib/workOrderStale'
import type { WorkOrderView } from '../../types/workOrder'
import styles from './WorkOrderPage.module.css'

type DialogKind = 'approve' | 'reject'

const STATUS_WORD = { draft: 'Draft', approved: 'Approved', rejected: 'Rejected' } as const

// A copy of the incident page's page-local skeleton pattern: there's no shared Skeleton.
function Skeleton() {
  return (
    <div className={styles.skeleton} aria-hidden="true">
      <span className={`${styles.bone} ${styles.boneTitle}`} />
      <div className={styles.skeletonPanel}>
        <span className={`${styles.bone} ${styles.boneBadge}`} />
        {[0, 1, 2, 3].map((bar) => (
          <span key={bar} className={`${styles.bone} ${styles.boneLine}`} />
        ))}
      </div>
      {[0, 1, 2, 3, 4].map((field) => (
        <div key={field} className={styles.skeletonField}>
          <span className={`${styles.bone} ${styles.boneShort}`} />
          <span className={`${styles.bone} ${styles.boneInput}`} />
        </div>
      ))}
    </div>
  )
}

function NotFound() {
  return (
    <div className={styles.notFound}>
      <h1 className={styles.notFoundTitle} tabIndex={-1}>
        This work order doesn’t exist.
      </h1>
      <p>It may have been removed, or the link is wrong.</p>
      <Link className={styles.primaryLink} to="/dispatch">
        Back to map
      </Link>
    </div>
  )
}

// Safari and Firefox don't focus a button on click, so `document.activeElement` can't name a dialog's opener.
function activatedControl(event: MouseEvent): HTMLElement | null {
  return event.target instanceof Element ? event.target.closest<HTMLElement>('button, a[href]') : null
}

const isTextEntry = (target: EventTarget | null) =>
  target instanceof HTMLTextAreaElement || (target instanceof HTMLInputElement && target.type === 'text')

// Below 768 px the decision bar is static while a text field has focus and fixed otherwise, so changing mode moves it.
// A press that takes focus out of a field (a tap on Save with the keyboard up) would move the bar between the press and
// the release and lose the click, so while a pointer is down the change waits for the release.
function useStaticWhileTyping() {
  const [inputFocused, setInputFocused] = useState(false)
  const pointerDown = useRef(false)

  useEffect(() => {
    const down = () => {
      pointerDown.current = true
    }
    const up = () => {
      pointerDown.current = false
    }
    document.addEventListener('pointerdown', down, true)
    document.addEventListener('pointerup', up, true)
    document.addEventListener('pointercancel', up, true)
    return () => {
      document.removeEventListener('pointerdown', down, true)
      document.removeEventListener('pointerup', up, true)
      document.removeEventListener('pointercancel', up, true)
    }
  }, [])

  const settle = () => {
    if (!pointerDown.current) {
      setInputFocused(isTextEntry(document.activeElement))
      return
    }
    // The click is dispatched right after the release, so the timeout runs once it has landed.
    const done = () => {
      document.removeEventListener('pointerup', done, true)
      document.removeEventListener('pointercancel', done, true)
      window.setTimeout(() => setInputFocused(isTextEntry(document.activeElement)), 0)
    }
    document.addEventListener('pointerup', done, true)
    document.addEventListener('pointercancel', done, true)
  }

  const onFocus = (event: FocusEvent) => {
    if (isTextEntry(event.target)) setInputFocused(true)
    else settle()
  }

  return { inputFocused, onFocus, onBlur: settle }
}

const formKey = (view: WorkOrderView) => `${view.workOrder.id}:${view.workOrder.version}:${view.workOrder.updatedAt}`

interface ViewProps {
  view: WorkOrderView
  form: FormState
  onEdit: <F extends FormField>(field: F, value: FormValues[F]) => void
  onReset: () => void
  actions: ReturnType<typeof useWorkOrder>
  activated: RefObject<HTMLElement | null>
}

// Everything that needs a loaded order.
function WorkOrderView({ view, form, onEdit, onReset, actions, activated }: ViewProps) {
  const { show } = useToast()
  const order = view.workOrder
  const draft = order.status === 'draft'
  const stale = staleKind(order)
  const dirty = dirtyFields(form).length > 0
  const errors = fieldErrors(form.current)
  const hasErrors = Object.keys(errors).length > 0
  const heading = useRef<HTMLHeadingElement>(null)
  const reloadRef = useRef<HTMLButtonElement>(null)
  const opener = useRef<HTMLElement | null>(null)
  const [dialog, setDialog] = useState<DialogKind | null>(null)
  const [dialogError, setDialogError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const { inputFocused, onFocus, onBlur } = useStaticWhileTyping()
  const [focusReload, setFocusReload] = useState(0)

  // Focus moves after the render that shows the new values, so the heading is read with its new text.
  const [focusHeading, setFocusHeading] = useState(0)

  useEffect(() => {
    if (focusReload > 0) reloadRef.current?.focus()
  }, [focusReload])

  useEffect(() => {
    if (focusHeading > 0) heading.current?.focus()
  }, [focusHeading])
  const openDialog = (kind: DialogKind) => {
    opener.current = activated.current
    setDialogError(null)
    setDialog(kind)
  }

  // The shared handling of a failed action; returns true when it was handled outside the open dialog.
  const handleFailure = (failure: ActionFailure): boolean => {
    switch (failure.kind) {
      case 'conflict':
        setDialog(null)
        setFocusReload((n) => n + 1)
        return true
      case 'notDraft':
        setDialog(null)
        show({
          message: failure.decidedBy
            ? `This order was already decided by ${failure.decidedBy}.`
            : 'This order was already decided.',
        })
        return true
      case 'stale':
      case 'notOpen':
        // The refetched order carries the reason: the banner (and the open approve dialog's line) show it. When
        // that refetch failed, nothing on screen says why, so the caller shows the message.
        return failure.refetched
      case 'error':
        return false
    }
  }

  const save = async () => {
    setActionError(null)
    const result = await actions.save(updatePayload(form, { id: order.id, version: order.version }))
    if (result.ok) show({ message: 'Changes saved' })
    else if (!handleFailure(result)) setActionError(result.message)
  }

  const refresh = async () => {
    setActionError(null)
    const result = await actions.refresh()
    if (result.ok) {
      show({ message: refreshToast(result.data) })
      setFocusHeading((n) => n + 1)
    } else if (!handleFailure(result)) setActionError(result.message)
  }

  const approve = async () => {
    setDialogError(null)
    const result = await actions.approve()
    if (result.ok) {
      setDialog(null)
      show({ message: 'Work order approved' })
    } else if (!handleFailure(result)) setDialogError(result.message)
  }

  const reject = async (reason: string) => {
    setDialogError(null)
    const result = await actions.reject(reason)
    if (result.ok) {
      setDialog(null)
      show({ message: 'Work order rejected' })
    } else if (!handleFailure(result)) setDialogError(result.message)
  }

  // Only a successful refetch replaces the typed text. A failed one keeps the edits and the banner; the page's error
  // line says what went wrong.
  const reload = async () => {
    const result = await actions.query.refetch()
    if (result.isError || result.data === undefined) return
    onReset()
    actions.clearConflict()
    setFocusHeading((n) => n + 1)
  }

  return (
    <>
      <div className={styles.banners}>
        {view.incident?.peopleInDanger && <EmergencyNotice />}
        {draft && (
          <>
            <StaleBanner
              order={order}
              incident={view.incident}
              refreshBlockedReason={refreshBlockReason(dirty)}
              refreshing={actions.pending === 'refresh'}
              onRefresh={() => void refresh()}
              onReject={() => openDialog('reject')}
            />
            <ConflictBanner
              conflict={actions.conflict}
              copyText={copyText(form, view.crewOptions)}
              onReload={() => void reload()}
              reloadRef={reloadRef}
            />
          </>
        )}
      </div>

      <div className={[styles.content, draft ? styles.withBar : ''].join(' ')}>
        <div>
          <p className={styles.eyebrow}>Work order · {STATUS_WORD[order.status]}</p>
          <h1 ref={heading} className={styles.title} tabIndex={-1}>
            {order.title}
          </h1>
        </div>
        <div className={styles.columns}>
          <div className={styles.facts}>
            <FactsPanel order={order} incident={view.incident} />
          </div>
          <div className={styles.formColumn} onFocus={onFocus} onBlur={onBlur}>
            {draft ? (
              <>
                <WorkOrderForm
                  state={form}
                  errors={errors}
                  editedFields={order.editedFields}
                  crewOptions={view.crewOptions}
                  descriptionSource={order.descriptionSource}
                  onChange={onEdit}
                />
                {actionError && (
                  <StatusLine tone="danger" live="polite">
                    {actionError}
                  </StatusLine>
                )}
                <DecisionBar
                  approveReason={approveBlockReason({ staleReason: stale, hasErrors, dirty })}
                  saveReason={saveBlockReason({ dirty, hasErrors })}
                  saving={actions.pending === 'save'}
                  approving={actions.pending === 'approve'}
                  staticPosition={inputFocused}
                  onSave={() => void save()}
                  onApprove={() => openDialog('approve')}
                  onReject={() => openDialog('reject')}
                />
              </>
            ) : (
              <DecidedSummary order={order} crewOptions={view.crewOptions} />
            )}
          </div>
        </div>
      </div>

      {dialog === 'approve' && (
        <ApproveDialog
          order={order}
          crewLabel={crewLabel(order.crewType, view.crewOptions)}
          staleReason={stale}
          sending={actions.pending === 'approve'}
          error={dialogError}
          onConfirm={() => void approve()}
          onCancel={() => setDialog(null)}
          opener={opener}
        />
      )}
      {dialog === 'reject' && (
        <RejectDialog
          sending={actions.pending === 'reject'}
          staleReason={stale}
          error={dialogError}
          onConfirm={(reason) => void reject(reason)}
          onCancel={() => setDialog(null)}
          opener={opener}
        />
      )}
    </>
  )
}

function WorkOrderScreen() {
  const config = useAppConfig()
  const townName = config.status === 'ready' ? config.config.townName : null
  const session = useSession()
  const signOut = useSignOut()
  const [params] = useSearchParams()
  const id = params.get('id') ?? ''
  const actions = useWorkOrder(id)
  const { query } = actions
  const data = query.data
  const stream = useWorkOrderStream(id, data?.workOrder.incidentId ?? null)
  const activated = useRef<HTMLElement | null>(null)

  // The form's saved and typed values. New server values (a save, a refresh, the stream) are folded in while
  // rendering: untouched fields take them, typed fields keep what was typed. A failed refetch keeps the edits.
  const [form, setForm] = useState<{ id: string; key: string | null; state: FormState | null }>({
    id,
    key: null,
    state: null,
  })
  const key = data ? formKey(data) : null
  if (form.id !== id) {
    setForm({ id, key: null, state: null })
  } else if (data && key !== form.key) {
    const values = valuesFrom(data.workOrder)
    setForm({ id, key, state: form.state ? formReducer(form.state, { type: 'server', values }) : initialForm(values) })
  }
  const formState = form.id === id ? form.state : null
  const dirty = data?.workOrder.status === 'draft' && formState !== null && dirtyFields(formState).length > 0

  // Leaving with unsaved changes asks first (back link, header link, browser back); closing the tab uses the
  // browser's own prompt.
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && (currentLocation.pathname !== nextLocation.pathname || currentLocation.search !== nextLocation.search),
  )
  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const notFound = query.error instanceof ApiError && query.error.status === 404 && !data
  const errorMessage = query.isError && !notFound ? (query.error?.message ?? DEFAULT_ERROR_MESSAGE) : null

  let body
  if (notFound) body = <NotFound />
  else if (data && formState)
    body = (
      <WorkOrderView
        view={data}
        form={formState}
        onEdit={(field, value) =>
          setForm((f) => (f.state ? { ...f, state: formReducer(f.state, { type: 'edit', field, value }) } : f))
        }
        onReset={() => setForm((f) => (f.state ? { ...f, state: formReducer(f.state, { type: 'reset' }) } : f))}
        actions={actions}
        activated={activated}
      />
    )
  else if (!errorMessage) body = <Skeleton />

  return (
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
            <Link className={styles.back} to={data ? incidentPath(data.workOrder.incidentId) : '/dispatch'}>
              <ArrowLeft className={styles.backIcon} aria-hidden="true" focusable="false" />
              {data ? 'Back to incident' : 'Back to map'}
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
      {blocker.state === 'blocked' && <LeaveDialog onStay={() => blocker.reset()} onLeave={() => blocker.proceed()} />}
    </div>
  )
}

// `/dispatch/work-order?id=` (Feature 8): check a drafted order against the incident, edit it, and approve or reject
// it. A stale draft can't be approved, an AI-written description is labelled, and approval asks once more.
export default function WorkOrderPage() {
  return (
    <ToastProvider>
      <WorkOrderScreen />
    </ToastProvider>
  )
}
