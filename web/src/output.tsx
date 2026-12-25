import { useEffect, useRef, useState } from 'react'
import { Info, Terminal } from 'lucide-react'
import { subscribe } from './api'

type Snapshot = {available: false} | {
  available: true
  chunks: ['stdout' | 'stderr', string][]
  closed: boolean
  truncated: boolean
  interrupted: boolean
}

export function Output({id}: {id: number}) {
  const [snapshot, setSnapshot] = useState<Snapshot>()
  const [connected, setConnected] = useState(true)
  const [follow, setFollow] = useState(true)
  const pane = useRef<HTMLPreElement>(null)

  useEffect(() => subscribe<Snapshot>(() => 'sessions/' + id + '/output', message => {
    setSnapshot(message)
    return message.available && !message.closed
  }, setConnected), [id])

  useEffect(() => {
    const view = pane.current
    if (follow && view) view.scrollTop = view.scrollHeight
  }, [follow, snapshot])

  if (!snapshot) return <div className="empty">{connected ? 'Connecting to output…' : 'Reconnecting to output…'}</div>
  if (!snapshot.available) return <div className="empty">
    <Terminal /><h3>No output available</h3>
    <p>Capture was off or this session has left the in-memory buffer.</p>
    <p>For a new session, select <strong>Show live output</strong> or use <strong>run --show-output</strong>.</p>
  </div>

  const status = snapshot.interrupted ? 'Interrupted' : snapshot.closed ? 'Stream ended' :
    connected ? 'Streaming' : 'Reconnecting…'
  return <>
    <div className="console">
      <div className="console-bar">
        <span role="status"><Terminal />{status}</span>
        <label><input type="checkbox" checked={follow} onChange={event => setFollow(event.target.checked)} />
          Follow latest</label>
      </div>
      {snapshot.truncated && <div className="output-notice">Earlier output was dropped to stay within the buffer limit.</div>}
      <pre ref={pane} tabIndex={0} aria-label="Session output" onScroll={event => {
        const view = event.currentTarget
        if (view.scrollHeight - view.clientHeight - view.scrollTop > 12) setFollow(false)
      }}>{snapshot.chunks.length ? snapshot.chunks.map(([channel, text], index) =>
          <span key={index} className={channel} title={channel}>{text}</span>) :
        snapshot.closed ? 'The process produced no output.' : 'Waiting for the process to write output…'}</pre>
    </div>
    <div className="note"><Info />Standard error appears in amber. Recent output is held in memory only.</div>
  </>
}
