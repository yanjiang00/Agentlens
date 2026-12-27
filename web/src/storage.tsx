import { useEffect, useState } from 'react'
import { Archive, ChevronRight, Database, HardDrive, Trash2 } from 'lucide-react'
import { api } from './api'
import { Dialog } from './dialogs'

type Usage = {
  used_bytes: number, budget_bytes: number, database_bytes: number,
  checkpoints: number, released: number, active: number,
}
type Cleanup = {
  id: string, session_id: number | null, root: string | null, checkpoints: number[],
  blobs: number, bytes: number, ignored: number,
}

function size(bytes: number) {
  const scale = bytes < 1024 ? 0 : bytes < 1024 ** 2 ? 1 : bytes < 1024 ** 3 ? 2 : 3
  return Number((bytes / 1024 ** scale).toFixed(2)) + ' ' + ['B', 'KiB', 'MiB', 'GiB'][scale]
}

export function Storage({session, close}: {session: number, close: () => void}) {
  const [usage, setUsage] = useState<Usage>()
  const [plan, setPlan] = useState<Cleanup>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState('')

  async function refresh() {
    setError('')
    setUsage(undefined)
    try { setUsage(await api<Usage>('storage')) }
    catch (err) { setError((err as Error).message) }
  }
  useEffect(() => { void refresh() }, [])

  async function review(session_id?: number) {
    setBusy(true)
    setError('')
    setResult('')
    try { setPlan(await api<Cleanup>('cleanup-plans', {session_id})) }
    catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }

  async function finish(confirm: boolean) {
    if (!plan) return
    setBusy(true)
    try {
      await api('cleanup-plans/' + plan.id + '/execute', {confirm})
      if (confirm) setResult('Cleanup complete. Removed ' + size(plan.bytes) + ' of stored content.')
      await refresh()
    } catch (err) {
      setUsage(undefined)
      setError((err as Error).message)
    } finally {
      setPlan(undefined)
      setBusy(false)
    }
  }

  const eligible = plan && (plan.blobs > 0 || plan.checkpoints.length > 0)
  return <Dialog title={plan ? 'Review cleanup' : 'Local storage'} close={() => !busy && close()}>
    <section className="storage">
      {error && <p className="warning" role="alert">{error}</p>}
      {result && <p className="success" role="status">{result}</p>}
      {!plan && usage && <>
        <h3><HardDrive />Stored content</h3>
        <div className="capacity"><strong>{size(usage.used_bytes)}</strong> of {size(usage.budget_bytes)}</div>
        <progress aria-label="Content budget" value={usage.used_bytes} max={usage.budget_bytes} />
        <p>Shared file versions count once across all workspaces. The history database uses another {size(usage.database_bytes)}.</p>
        <div className="totals"><span><Archive />{usage.checkpoints} available checkpoints</span>
          <span>{usage.released} released</span></div>
        <h3>Cleanup options</h3>
        {usage.active > 0 && <p className="warning">Finish all active or unverified sessions before cleanup.</p>}
        <button disabled={busy || usage.active > 0} onClick={() => review()}>
          <Database /><span>Review unused content<small>Only files with no checkpoint references across the store.</small></span>
          <ChevronRight /></button>
        {session > 0 && <button disabled={busy || usage.active > 0} onClick={() => review(session)}>
          <Archive /><span>Review session #{session}<small>Release eligible checkpoints from the selected session.</small></span>
          <ChevronRight /></button>}
        <small>You can review the impact before confirming. Workspace files stay unchanged.</small>
      </>}
      {plan && <>
        <h3><Trash2 />{plan.session_id ? 'Release checkpoints for session #' + plan.session_id : 'Remove unused content'}</h3>
        {plan.root && <code>{plan.root}</code>}
        <div className="capacity"><strong>{size(plan.bytes)}</strong> across {plan.blobs} stored {plan.blobs === 1 ? 'file' : 'files'}</div>
        {plan.checkpoints.length > 0 && <>
          <p>Checkpoints selected for permanent release</p>
          <code>{plan.checkpoints.map(id => '#' + id).join(', ')}</code>
          <p className="warning">Diffs, exports and undo that need these checkpoints will become unavailable.
            Session events and recovery records will remain.</p>
        </>}
        {!plan.session_id && eligible && <p>Only unreferenced file content will be permanently removed. All checkpoints will remain.</p>}
        {!eligible && <p>Nothing eligible for cleanup.</p>}
        {plan.ignored > 0 && <p>Skipped {plan.ignored} unrecognized entries.</p>}
        <small>Shared content and workspace files are preserved.</small>
      </>}
      {!usage && !error && <p>Checking storage…</p>}
    </section>
    <footer>{plan ? <>
      <button disabled={busy} onClick={() => finish(false)}>Cancel</button>
      {eligible && <button className="danger" disabled={busy} onClick={() => finish(true)}>
        {plan.session_id ? 'Release checkpoints' : 'Delete unused content'}</button>}
    </> : <button disabled={busy} onClick={refresh}>Refresh</button>}</footer>
  </Dialog>
}
