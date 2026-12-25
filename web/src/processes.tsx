import { useEffect, useState } from 'react'
import { Info, Monitor } from 'lucide-react'
import { api } from './api'
import { Dialog } from './dialogs'

type Match = {
  pid: number
  name: string
  match: 'name' | 'executable'
  cpu_percent: number | null
  rss_bytes: number
  status: string
}

export function Processes({close}: {close: () => void}) {
  const [rows, setRows] = useState<Match[]>()
  const [error, setError] = useState('')
  useEffect(() => {
    let cancelled = false
    let timer: number
    async function sample() {
      try {
        const result = await api<Match[]>('processes')
        if (!cancelled) {setRows(result); setError('')}
      } catch {
        if (!cancelled) setError('Unable to refresh processes. Retrying…')
      }
      if (!cancelled) timer = window.setTimeout(sample, 2500)
    }
    sample()
    return () => {cancelled = true; clearTimeout(timer)}
  }, [])

  return <Dialog title="External processes" close={close}>
    <section className="processes">
      <h3><Monitor />Local CLI matches <span className="badge">Read only</span></h3>
      <p>These processes run outside controlled sessions. A name match can be ambiguous.
        Only sessions launched by AgentLens have controls and file history.</p>
      {error && <p className="warning" role="alert">{error}</p>}
      {!rows && !error && <p>Checking local processes…</p>}
      {rows && !rows.length && <div className="empty">No external CLI matches found.</div>}
      {rows?.map(row => <div key={row.pid} className="process">
        <div><strong>{row.name}</strong><small>PID {row.pid} · {row.match} match</small></div>
        <span className="badge">{row.status}</span>
        <span>{row.cpu_percent == null ? '—' : row.cpu_percent.toFixed(1) + '%'}<small>CPU</small></span>
        <span>{(row.rss_bytes / 1048576).toFixed(1)} MiB<small>Memory</small></span>
      </div>)}
      <div className="note"><Info />Refreshes while open. CPU needs two samples. Matches are not saved.</div>
    </section>
  </Dialog>
}
