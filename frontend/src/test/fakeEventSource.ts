import type { EventSourceLike } from '../api/stream'

// A stand-in for the browser's EventSource. Tests drive it by hand: open, error (with the readyState the browser
// would leave), named events and close. `FakeEventSource.instances` lists every one created, newest last.
export class FakeEventSource implements EventSourceLike {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSED = 2
  static instances: FakeEventSource[] = []

  readonly url: string
  readyState = FakeEventSource.CONNECTING
  onopen: ((event: Event) => void) | null = null
  onerror: ((event: Event) => void) | null = null
  private readonly listeners = new Map<string, Set<(event: MessageEvent) => void>>()

  constructor(url: string) {
    this.url = url
    FakeEventSource.instances.push(this)
  }

  static latest(): FakeEventSource {
    const latest = FakeEventSource.instances.at(-1)
    if (!latest) throw new Error('no EventSource was opened')
    return latest
  }

  static reset() {
    FakeEventSource.instances = []
  }

  addEventListener(name: string, listener: (event: MessageEvent) => void) {
    const set = this.listeners.get(name) ?? new Set()
    set.add(listener)
    this.listeners.set(name, set)
  }

  removeEventListener(name: string, listener: (event: MessageEvent) => void) {
    this.listeners.get(name)?.delete(listener)
  }

  close() {
    this.readyState = FakeEventSource.CLOSED
  }

  get closed(): boolean {
    return this.readyState === FakeEventSource.CLOSED
  }

  emitOpen() {
    this.readyState = FakeEventSource.OPEN
    this.onopen?.(new Event('open'))
  }

  // A dropped connection leaves CONNECTING (the browser retries); an HTTP error answer leaves CLOSED (it doesn't).
  emitError(readyState: number = FakeEventSource.CONNECTING) {
    this.readyState = readyState
    this.onerror?.(new Event('error'))
  }

  emit(name: string, data: unknown) {
    const event = new MessageEvent(name, { data: typeof data === 'string' ? data : JSON.stringify(data) })
    this.listeners.get(name)?.forEach((listener) => listener(event))
  }
}
