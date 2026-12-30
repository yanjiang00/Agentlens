export const installedCLI = 'agentlens-rewind' + (location.port === '8765' ? '' : ' --port ' + (location.port || '80'))

export type Session = {
  id: number
  alert_count: number
  root: string
  name: string
  state: string
  protection: string
  detail: string | null
  pid: number | null
  cpu_percent: number | null
  rss_bytes: number | null
  sample_error: string | null
  started: string
  ended: string | null
  exit_code: number | null
  final: number | null
}

export type Activity = {
  released: number
  id: number
  kind: string
  path: string | null
  before_id: number | null
  after_id: number | null
  detail: string | null
  created: string
  tool_call?: {server: string, tool: string, status: string, duration_ms: number}
  alert?: {rule: string, title: string, message: string, source_id: number | null}
}

export type Summary = {
  released: number
  files: number
  points: number
  tool_calls: number | null
  latest: number | null
  excluded: number
  skipped: [string, string][]
}

export type Plan = {id: string, root: string, path: string, diff: string}

async function request(path: string, body?: unknown) {
  const response = await fetch('/api/' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: {
      Authorization: 'Bearer ' + (sessionStorage.token || ''),
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
  })
  if (response.status === 403) {
    sessionStorage.removeItem('token')
    window.dispatchEvent(new Event('disconnected'))
  }
  if (!response.ok) throw new Error((await response.json()).detail || 'Request failed')
  return response
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  return (await request(path, body)).json()
}

export async function downloadOriginal(event: Activity) {
  const response = await request('events/' + event.id + '/original')
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = event.path?.split('/').pop() + '.checkpoint-' + event.before_id + '.backup'
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 10000)
}

export async function connect() {
  const ticket = location.hash.slice(1)
  if (ticket) {
    history.replaceState(null, '', location.pathname)
    const result = await api<{token: string}>('dashboard/connect', {ticket})
    if (sessionStorage.token !== result.token) sessionStorage.removeItem('selection')
    sessionStorage.token = result.token
  }
  return Boolean(sessionStorage.token)
}

export function subscribe<T>(path: () => string, receive: (message: T) => boolean,
                             status: (connected: boolean) => void) {
  let socket: WebSocket
  let timer: number
  let closed = false
  function open() {
    socket = new WebSocket('ws://' + location.host + '/api/' + path(), ['agentlens', sessionStorage.token])
    socket.onopen = () => status(true)
    socket.onmessage = event => {
      if (!closed && !receive(JSON.parse(event.data))) {
        closed = true
        socket.close()
      }
    }
    socket.onclose = () => {
      if (closed) return
      status(false)
      timer = window.setTimeout(open, 1500)
    }
  }
  open()
  return () => {
    closed = true
    clearTimeout(timer)
    socket.close()
  }
}

export function follow(id: number, after: number, refresh: () => void,
                       status: (connected: boolean) => void) {
  return subscribe<Activity>(() => 'events?session_id=' + id + '&after=' + after, event => {
    after = event.id
    refresh()
    return true
  }, status)
}

export const newest = Number.MAX_SAFE_INTEGER
export const clock = (raw: string) => new Date(raw.replace(' ', 'T') + 'Z')
export const timestamp = (raw: string) => clock(raw).toLocaleTimeString('en-GB')
export function state(row: Session) {
  if (row.state === 'exited' && row.name === 'Mock agent' && row.exit_code === 0) return 'Completed'
  return row.state[0].toUpperCase() + row.state.slice(1)
}
