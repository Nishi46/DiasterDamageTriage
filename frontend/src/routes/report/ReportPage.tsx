import { useState } from 'react'
import { StartupStatus } from '../../components/StartupStatus'
import { ResidentChrome } from '../../components/ui/ResidentChrome'
import { AppConfigProvider, useAppConfig } from '../../lib/config/AppConfigProvider'
import { ReportConfirmation } from './components/ReportConfirmation'
import { ReportForm, type SentReport } from './ReportForm'

// The /report route: start-up (screen L) → form (screens 1–4) → confirmation (screen 5).
// W1: no passcode gate (task 54, Feature 11) and no confirmation polling (task 46, W2).
export default function ReportPage() {
  return (
    <AppConfigProvider>
      <ReportPageBody />
    </AppConfigProvider>
  )
}

function ReportPageBody() {
  const config = useAppConfig()
  const [sent, setSent] = useState<SentReport | null>(null)
  // A new key gives a fresh form: empty fields, location reset and a new client_submission_id.
  const [formKey, setFormKey] = useState(0)

  const townName = config.status === 'ready' ? config.config.townName : undefined

  const reportAnother = () => {
    setSent(null)
    setFormKey((n) => n + 1)
  }

  let body
  if (config.status !== 'ready') {
    body = <StartupStatus status={config.status} onRetry={config.retry} />
  } else if (sent) {
    body = (
      <ReportConfirmation
        receipt={sent.receipt}
        text={sent.text}
        photo={sent.photo}
        chosen={sent.chosen}
        onReportAnother={reportAnother}
      />
    )
  } else {
    body = <ReportForm key={formKey} config={config.config} onSent={setSent} focusHeading={formKey > 0} />
  }

  return <ResidentChrome townName={townName}>{body}</ResidentChrome>
}
