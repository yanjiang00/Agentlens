import { useEffect, useState } from 'react'
import { Activity as Pulse, ArrowRight, ChevronLeft, ChevronRight, CircleCheck, FileMinus2,
  FilePenLine, FilePlus2, Files, Info, ListFilter, Pause, Play, RotateCcw, ShieldOff, Terminal, TriangleAlert, Wrench } from 'lucide-react'
import { api, newest, timestamp, type Activity, type Session, type Summary } from './api'
import { BatchUndo, Inspector } from './dialogs'
import { Output } from './output'
import { RuleDialog } from './rules'

const tabs = ['File changes', 'Activity', 'Exclusions', 'Output', 'Tool calls', 'Alerts']
const icons = [Files, Pulse, ShieldOff, Terminal, Wrench, TriangleAlert]
const kinds = ['created', 'modified', 'deleted']
const maxSelection = 50
const labels: Record<string, string> = {
  baseline: 'Baseline saved', observed: 'Checkpoint saved', final: 'Final checkpoint',
  preparing: 'Preparing session', running: 'Process started', exited: 'Process exited',
  restored: 'Undo verified', degraded: 'Protection degraded', coverage_changed: 'Coverage changed',
  released: 'Checkpoints released',
  mcp_connected: 'MCP proxy started', mcp_closed: 'MCP proxy closed',
  mcp_transport_error: 'MCP transport error',
  paused: 'Session paused', resumed: 'Session resumed', pause_interrupted: 'Pause interrupted',
}

export function Pager({page, more, back, next}: {
  page: number, more: boolean, back: () => void, next: () => void
}) {
  if (!page && !more) return null
  return <div className="pager">
    <button disabled={!page} onClick={back}><ChevronLeft /> Newer</button>
    <span>Page {page + 1}</span>
    <button disabled={!more} onClick={next}>Older <ChevronRight /></button>
  </div>
}

function Row({event, inspect, review}: {
  event: Activity, inspect: () => void, review: (tab: number, id: number) => void
}) {
  const {kind, path, detail, created, before_id, after_id} = event
  if (event.alert) {
    const {rule, title, message, source_id} = event.alert
    const files = rule === 'file_burst'
    return <article className="alert-row">
      <TriangleAlert />
      <div>
        <strong>{title}</strong>
        <time title={created + ' UTC'}>{timestamp(created)}</time>
        <p>{message}</p>
        {source_id != null && <button onClick={() => review(files ? 0 : 4, source_id)}>
          {files ? 'View file changes' : 'View tool calls'} · #{source_id} <ChevronRight />
        </button>}
      </div>
    </article>
  }
  const call = event.tool_call
  if (call) return <div className="row tool">
    <span className="filename"><span className="fileicon"><Wrench /></span>
      <span>{call.tool}<small>{call.server} · MCP</small></span></span>
    <span><span className={'badge ' + (call.status === 'success' ? 'created' : 'interrupted')}>
      {call.status.replaceAll('_', ' ')}</span></span>
    <span className="elapsed">{call.duration_ms.toLocaleString()} ms</span>
    <time>{timestamp(created)}</time><span className="muted">#{event.id}</span>
  </div>
  const file = kinds.includes(kind)
  const Icon = ({created: FilePlus2, modified: FilePenLine, deleted: FileMinus2,
    restored: RotateCcw, paused: Pause, resumed: Play} as Record<string, typeof Pulse>)[kind] || CircleCheck
  const body = <>
    <span className="filename"><span className={'fileicon ' + kind}><Icon /></span>
      <span>{file ? path : (labels[kind] || kind.replaceAll('_', ' '))}
        {!file && (path || detail) && <small>{path || detail}</small>}</span>
    </span>
    <span>{file && <span className={'badge ' + kind}>{kind}</span>}</span>
    <span className="pair">{before_id && <>#{before_id} <ArrowRight /></>}{after_id && '#' + after_id}</span>
    <time>{timestamp(created)}</time>
    {file && (event.released ? <span className="muted">Released</span> :
      <span className="view">View diff <ChevronRight /></span>)}
  </>
  return file && !event.released ? <button className="row" onClick={inspect}>{body}</button> :
    <div className="row">{body}</div>
}

export function Timeline({session, summary, revision, done}: {
  session: Session, summary?: Summary, revision: number, done: (text: string) => void
}) {
  const [tab, setTab] = useState(0)
  const [pages, setPages] = useState([newest])
  const [events, setEvents] = useState<Activity[]>()
  const [coverage, setCoverage] = useState<Summary>()
  const [event, inspect] = useState<Activity>()
  const [selection, select] = useState<Activity[]>([])
  const [reviewing, review] = useState(false)
  const [rules, setRules] = useState(false)
  const [error, setError] = useState('')
  const page = pages.length - 1
  const before = pages[page]
  const size = 10
  const rows = events?.slice(0, size) || []
  const selectable = tab === 0 && !!session.ended
  const eligible = rows.filter(row => !row.released && !selection.some(item => item.path === row.path))
  const uniquePage = new Set(eligible.map(row => row.path)).size === eligible.length
  const showPicker = selectable && (eligible.length > 0 || selection.length > 0)
  useEffect(() => {
    if (tab === 3) return
    let current = true
    const filter = tab === 0 ? '&files=true' : tab === 4 ? '&tools=true' : tab === 5 ? '&alerts=true' : ''
    const prefix = 'events?session_id=' + session.id + filter
    const result = tab === 2 ?
      api<Summary>('sessions/' + session.id + '/summary?limit=' + size + '&offset=' + page * size)
      : api<Activity[]>(prefix + '&before=' + before + '&limit=' + (size + 1))
    result.then(rows => {
      if (!current) return
      setError('')
      if (Array.isArray(rows)) setEvents(rows)
      else setCoverage(rows)
    }).catch(err => current && setError(err.message))
    return () => { current = false }
  }, [session.id, revision, pages, tab])

  function navigate(index: number, cursors: number[]) {
    setError('')
    setTab(index)
    setPages(cursors)
    setEvents(undefined)
    setCoverage(undefined)
  }

  function completed(message: string) {
    select([])
    review(false)
    inspect(undefined)
    done(message)
  }

  return <section className="panel">
    <nav>{tabs.map((name, i) => {
      const Icon = icons[i]
      return <button key={i} aria-pressed={i === tab} onClick={() => navigate(i, [newest])}>
        <Icon />{name}{i === 2 && summary && <b>{summary.excluded}</b>}
        {i === 4 && summary?.tool_calls != null && <b>{summary.tool_calls}</b>}
        {i === 5 && session.alert_count > 0 && <b className="alert-count">{session.alert_count}</b>}
      </button>
    })}</nav>
    {pages[0] !== newest ? <div role="status" className="alert-bar">
      <TriangleAlert />History through event #{pages[0] - 1}
      <button onClick={() => navigate(tab, [newest])}>Latest<ChevronRight /></button>
    </div> : session.alert_count > 0 && tab !== 5 && <div role="status" className="alert-bar">
      <TriangleAlert />{session.alert_count} {session.alert_count === 1 ? 'alert' : 'alerts'} in this session
      <button onClick={() => navigate(5, [newest])}>Review<ChevronRight /></button>
    </div>}
    {error && <p className="warning">{error}</p>}
    {tab === 5 && <div className="selection-bar">
      <span>Alerts use the rules in effect at launch.</span>
      <button onClick={() => setRules(true)}>Session rules</button>
    </div>}
    {showPicker && <div className="selection-bar">
      <button disabled={!eligible.length || !uniquePage || eligible.length + selection.length > maxSelection}
        title={uniquePage ? 'Add available changes on this page' : 'Select one change per file'}
        onClick={() => select([...selection, ...eligible])}>Select page</button>
      <span role="status">{selection.length ? selection.length + ' of ' + maxSelection + ' selected' :
        'Select one change per file'}</span>
      {selection.length > 0 && <>
        <button onClick={() => select([])}>Clear</button>
        <button className="primary" onClick={() => review(true)}><RotateCcw />Review undo</button>
      </>}
    </div>}
    {tab === 3 ? <Output id={session.id} /> : tab === 2 ? <>
      <div className="note"><Info />{coverage?.latest ?
        'Excluded paths at checkpoint #' + coverage.latest + '. Their contents cannot be restored.' :
        'Waiting for checkpoint coverage.'}</div>
      {coverage?.skipped.map(([path, reason]) =>
        <div className="excluded" key={path}><code>{path}</code><span>{reason}</span></div>)}
      {coverage?.latest && !coverage.excluded && <div className="empty">No excluded paths.</div>}
    </> : <>
      {tab !== 5 && <div className={'row headings' + (tab === 4 ? ' tool' : showPicker ? ' pickable' : '')}>
        <span>{tab === 4 ? 'Tool / server' : tab ? 'Event' : 'File path'}</span>
        <span>{tab === 4 ? 'Status' : tab ? 'Result' : 'Change'}</span>
        <span>{tab === 4 ? 'Duration' : tab ? 'Details' : 'Checkpoints'}</span>
        <span>Local time</span>{tab === 4 && <span>Event</span>}</div>}
      {rows.map(row => {
        const content = <Row key={row.id} event={row} inspect={() => inspect(row)}
          review={(target, id) => navigate(target, [id + 1])} />
        if (!showPicker) return content
        const selected = selection.some(item => item.id === row.id)
        const blocked = !selected && (!eligible.includes(row) || selection.length >= maxSelection)
        return <div key={row.id} className={'pick-row' + (selected ? ' selected' : '')}>
          {!row.released && <input type="checkbox" checked={selected} disabled={blocked}
            aria-label={'Select ' + row.path + ' at checkpoint ' + row.after_id}
            title={blocked ? 'Select up to 50 distinct files. Clear an earlier choice first.' : undefined}
            onChange={() => select(selected ? selection.filter(item => item.id !== row.id) : [...selection, row])} />}
          {content}
        </div>
      })}
      {!events?.length && !error && <div className="empty"><ListFilter />
        {!events ? 'Loading activity…' : tab === 5 ? 'No alerts recorded for this session.' :
          tab !== 4 ? 'No changes observed on this page.' :
          summary?.tool_calls == null ? 'No MCP proxy recorded. Configure your client to run the server through agentlens proxy.' :
          'No completed tool calls recorded.'}</div>}
      <div className="note"><Info />{tab === 5 ?
        'Local rules flag unusual activity for review. They never pause or stop a session. Tool rules require the MCP proxy.' :
        tab === 4 ?
        'Only calls through the MCP proxy appear here. Calls cannot establish who changed a file.' :
        'Changes come from workspace checkpoints. Other processes may have edited these files.'}</div>
    </>}
    <Pager page={page} more={tab === 2 ? (coverage?.excluded || 0) > (page + 1) * size :
      (events?.length || 0) > size} back={() => navigate(tab, pages.slice(0, -1))}
      next={() => navigate(tab, [...pages, events?.[size - 1]?.id || newest])} />
    {event && <Inspector event={event} idle={!!session.ended} close={() => inspect(undefined)} done={completed} />}
    {reviewing && <BatchUndo selection={selection} close={() => review(false)} done={completed} />}
    {rules && <RuleDialog session={session.id} history close={() => setRules(false)} />}
  </section>
}
