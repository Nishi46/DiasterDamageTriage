import { vi } from 'vitest'

type Listener = (event: ProgressEvent) => void

// A minimal XMLHttpRequest double: tests drive the upload and the response by hand.
export class FakeXhr {
  static instances: FakeXhr[] = []

  method = ''
  url = ''
  body: Document | XMLHttpRequestBodyInit | null = null
  requestHeaders: Record<string, string> = {}
  responseHeaders: Record<string, string> = {}
  withCredentials = false
  timeout = 0
  status = 0
  responseText = ''
  aborted = false

  onload: (() => void) | null = null
  onerror: (() => void) | null = null
  ontimeout: (() => void) | null = null
  onabort: (() => void) | null = null
  upload: { onprogress: Listener | null } = { onprogress: null }

  constructor() {
    FakeXhr.instances.push(this)
  }

  open(method: string, url: string) {
    this.method = method
    this.url = url
  }

  setRequestHeader(name: string, value: string) {
    this.requestHeaders[name] = value
  }

  getResponseHeader(name: string): string | null {
    const key = Object.keys(this.responseHeaders).find((header) => header.toLowerCase() === name.toLowerCase())
    return key === undefined ? null : this.responseHeaders[key]
  }

  send(body: Document | XMLHttpRequestBodyInit | null = null) {
    this.body = body
  }

  abort() {
    this.aborted = true
    this.onabort?.()
  }

  // Test controls
  progress(loaded: number, total: number, lengthComputable = true) {
    this.upload.onprogress?.({ loaded, total, lengthComputable } as ProgressEvent)
  }

  respond(status: number, body: unknown, headers: Record<string, string> = {}) {
    this.status = status
    this.responseText = typeof body === 'string' ? body : JSON.stringify(body)
    this.responseHeaders = headers
    this.onload?.()
  }

  failNetwork() {
    this.status = 0
    this.onerror?.()
  }

  failTimeout() {
    this.status = 0
    this.ontimeout?.()
  }
}

export function installFakeXhr(): typeof FakeXhr {
  FakeXhr.instances = []
  vi.stubGlobal('XMLHttpRequest', FakeXhr)
  return FakeXhr
}

export function lastXhr(): FakeXhr {
  const xhr = FakeXhr.instances[FakeXhr.instances.length - 1]
  if (!xhr) throw new Error('No XMLHttpRequest was created')
  return xhr
}
