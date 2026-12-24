import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowLeft, ArrowRight, Check, Download, FileDiff, History, X } from 'lucide-react'
import { api, downloadOriginal, type Activity, type Plan } from './api'

export function Dialog({title, close, children}: {
  title: string, close: () => void, children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} aria-label={title} onCancel={event => {
    event.preventDefault()
    close()
  }}>
    <header><h2>{title}</h2><button className="icon" aria-label="Close" onClick={close}><X /></button></header>
    {children}
  </dialog>
}

function Diff({text}: {text: string}) {
  const [action, from, to, ...lines] = text.trimEnd().split('\n')
  return <>
    <pre className="patch">{lines.length ? lines.map((line, i) =>
      <span key={i} className={line.startsWith('@@') ? 'hunk' :
        line.startsWith('+') ? 'add' : line.startsWith('-') ? 'remove' : ''}>{line + '\n'}</span>
    ) : 'No text changes'}</pre>
    <details><summary>Checkpoint details</summary><code>{[action, from, to].join('\n')}</code></details>
  </>
}

export function Inspector({event, idle, close, done}: {
  event: Activity, idle: boolean, close: () => void, done: (message: string) => void
}) {
  const [diff, setDiff] = useState('')
  const [plan, setPlan] = useState<Plan>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const action = event.kind === 'created' ? 'Delete' : event.kind === 'modified' ? 'Overwrite' : 'Restore'
  useEffect(() => {
    api<{diff: string}>('events/' + event.id + '/diff')
      .then(value => setDiff(value.diff)).catch(err => setError(err.message))
  }, [event.id])

  async function submit() {
    setBusy(true)
    setError('')
    try {
      if (!plan) {
        setPlan(await api<Plan>('recovery-plans', {event_id: event.id}))
      } else {
        await api('recovery-plans/' + plan.id + '/execute', {confirm: true})
        done('Undo verified for ' + plan.path)
      }
    } catch (err) {
      setPlan(undefined)
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return <Dialog title={plan ? 'Confirm undo' : 'File diff'} close={() => !busy && close()}>
    <section>
      {plan ? <>
        <p>{action} this file to return to checkpoint #{event.before_id}?</p>
        <code className="fullpath">{plan.root}/{plan.path}</code>
        <p className="muted">Review the reverse diff below. Pause other writers. This preview expires in two minutes.</p>
      </> : <>
        <h3><FileDiff />{event.path}</h3>
        <p className="muted">Checkpoint #{event.before_id} <ArrowRight size={14} /> #{event.after_id}</p>
      </>}
      {diff ? <Diff text={plan?.diff || diff} /> : !error && 'Loading diff…'}
      {error && <p className="warning" role="alert">{error}</p>}
      {!plan && event.kind !== 'created' && <button disabled={busy}
        onClick={() => downloadOriginal(event).catch(err => setError(err.message))}>
        <Download /> Download checkpoint #{event.before_id}
      </button>}
      {!idle && <p className="warning">Wait for the session to finish before undoing a change.</p>}
    </section>
    <footer>
      {plan ? <button disabled={busy} onClick={() => setPlan(undefined)}><ArrowLeft /> Back</button>
        : <button disabled={busy} onClick={close}>Close</button>}
      <button className={plan && action !== 'Restore' ? 'danger' : 'primary'}
        disabled={busy || !idle || !diff} onClick={submit}>
        {plan ? <Check /> : <History />}{plan ? action + ' file' : 'Preview undo'}
      </button>
    </footer>
  </Dialog>
}
