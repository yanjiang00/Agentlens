import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowRight, Boxes, ChevronRight, CircleCheck, CircleHelp, Clock3, Cpu, Database,
  FileDiff, Folder, HardDrive, History, Layers, Menu, Monitor, Pause, Play, Plus, ShieldCheck, SlidersHorizontal, Square, Terminal, TriangleAlert, X } from 'lucide-react'
import { api, clock, connect, follow, installedCLI, newest, state, timestamp, type Activity, type Session, type Summary } from './api'
import { Dialog } from './dialogs'
import { Processes } from './processes'
import { Storage } from './storage'
import { RuleDialog } from './rules'
import { AgentChoices, Launcher, type Catalog } from './launcher'
import { Pager, Timeline } from './activity'
import './styles.css'

function Brand() {
  return <div className="brand"><svg viewBox="0 0 36 36" fill="none" aria-hidden="true">
    <path d="M7 25a13 13 0 1 1 7 5" stroke="currentColor" strokeWidth="4" strokeLinecap="round"/>
    <path d="M18 10v8l6 3M5 18l-1 8 8-2" stroke="currentColor" strokeWidth="3.6"
      strokeLinecap="round" strokeLinejoin="round"/></svg>AgentLens</div>
}

function Help() {
  return <>
    <p>Choose <strong>New session</strong> to review local agents and approved workspaces.
      An exit code of zero only indicates that the process exited normally. Check the file changes.</p>
    <p>Run a trusted batch command from the project directory through AgentLens.</p>
    <code>{installedCLI} --workspace /path/to/project run -- PROGRAM ARG</code>
    <p>From a source checkout, replace <b>agentlens-rewind</b> with <b>.venv/bin/python -m agentlens</b>.</p>
    <p>Or use <strong>Run demo</strong> to watch a mock agent edit a new temporary project. No model or account is needed.</p>
    <p>After the session ends, inspect the diffs and preview an undo for the selected files. Pause other writers before confirming.</p>
    <a href="/assets/licenses.txt" target="_blank" rel="noreferrer">Dashboard licenses</a>
  </>
}

function SessionList({rows, selected, select, pages, paginate}: {
  rows: Session[], selected: number, select: (id: number) => void,
  pages: number[], paginate: (pages: number[]) => void
}) {
  return <>
    <div className="sidehead"><Layers /> Sessions</div>
    <div className="sessions">
      {rows.slice(0, 10).map(row => <button key={row.id} aria-current={row.id === selected}
        onClick={() => select(row.id)}>
        <span><i className={row.state} title={state(row)} />{row.name}
          {row.alert_count > 0 && <TriangleAlert className="alert-icon" aria-label={row.alert_count + ' alerts'} />}
          <small>#{row.id}</small></span>
        <span className="folder">{row.root.split('/').pop()}</span>
        <small>{clock(row.started).toLocaleDateString('en-US', {month:'short', day:'numeric'})}
          {' · '}{timestamp(row.started)}</small>
      </button>)}
      {!rows.length && <p>No sessions yet</p>}
    </div>
    <Pager page={pages.length - 1} more={rows.length > 10} back={() => paginate(pages.slice(0,-1))}
      next={() => paginate([...pages, rows[9].id])} />
  </>
}

function SessionView({id, canPause, onControl}: {id: number, canPause: boolean, onControl: (row: Session) => void}) {
  const [session, setSession] = useState<Session>()
  const [summary, setSummary] = useState<Summary>()
  const [revision, setRevision] = useState(0)
  const [live, setLive] = useState(false)
  const [stop, setStop] = useState<'Stop' | 'Force stop'>()
  const [controlling, setControlling] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const refresh = () => setRevision(n => n + 1)

  useEffect(() => {
    let dispose: (() => void) | undefined
    let cancelled = false
    let retry: number
    let batch = 0
    function subscribe() {
      api<Activity[]>('events?limit=1&before=' + newest + '&session_id=' + id).then(events => {
        if (cancelled) return
        refresh()
        dispose = follow(id, events[0]?.id || 0, () => {
          if (!batch) batch = window.setTimeout(() => {batch = 0; refresh()}, 120)
        }, setLive)
      }).catch(() => {if (!cancelled) retry = window.setTimeout(subscribe, 2000)})
    }
    subscribe()
    return () => {cancelled = true; clearTimeout(batch); clearTimeout(retry); dispose?.()}
  }, [id])

  useEffect(() => {
    let cancelled = false
    async function update() {
      try {
        const path = 'sessions/' + id
        const [row, stats] = await Promise.all([api<Session>(path), api<Summary>(path + '/summary?limit=1')])
        if (!cancelled) {
          setSession(row)
          setSummary(stats)
          setError('')
        }
      } catch (err) {
        if (!cancelled) setError((err as Error).message)
      }
    }
    update()
    const timer = window.setInterval(live ? update : refresh, live ? 2500 : 3500)
    return () => {cancelled = true; clearInterval(timer)}
  }, [id, revision, live])

  if (!session) return <p>{error || 'Loading session…'}</p>
  const s = session
  const metrics = [
    {label:'Files changed', icon: FileDiff, value: summary?.files},
    {label:'Checkpoints', icon: History, value: summary?.points},
    {label:'CPU', icon: Cpu, value: s.cpu_percent?.toFixed(1), unit:'%'},
    {label:'Memory', icon: HardDrive, value: s.rss_bytes == null ? null : (s.rss_bytes / 1048576).toFixed(1), unit:'MiB'},
  ]
  async function control(action: string) {
    setControlling(true)
    setNotice('')
    try {
      const updated = await api<Session>('sessions/' + id + '/' + action, {})
      setSession(updated)
      onControl(updated)
    } catch (err) { setNotice((err as Error).message) }
    refresh()
    setControlling(false)
    setStop(undefined)
  }
  return <>
    <div className="title">
      <div>
        <h1>{s.name} <span className={'badge ' + s.state}><i className={s.state} />{state(s)}</span></h1>
        <p className="path"><Folder />{s.root}</p>
      </div>
      {['running', 'paused', 'stopping'].includes(s.state) && <div className="controls">
        {canPause && s.state === 'running' && s.exit_code == null &&
          <button disabled={controlling} onClick={() => control('pause')}><Pause />Pause</button>}
        {canPause && s.state === 'paused' && <button className="primary" disabled={controlling}
          onClick={() => control('resume')}><Play />Resume</button>}
        <button disabled={controlling} className="stop" onClick={() => setStop(s.state === 'stopping' ? 'Force stop' : 'Stop')}>
          <Square />{s.state === 'stopping' ? 'Force stop' : 'Stop'}</button>
      </div>}
    </div>
    <div className="meta">
      <span><Clock3 />{clock(s.started).toLocaleDateString('en-US',{month:'short', day:'numeric', year:'numeric'})}
        {' · '}{timestamp(s.started)} {s.ended && '– ' + timestamp(s.ended)}</span>
      {s.pid && <span><Terminal />PID {s.pid}</span>}
      {s.exit_code != null && <span>Exit {s.exit_code}</span>}
      <span><ShieldCheck />{s.protection === 'healthy' ? 'Healthy' : 'Degraded'} protection</span>
      <span className="live"><i className={live ? 'running' : 'unknown'} />{live ? 'Live feed' : 'Reconnecting'}</span>
    </div>
    {error && <p className="warning">{error}</p>}
    {s.state === 'paused' && <p className="warning" role="status">
      The session is paused. File monitoring continues. Network requests and external work may still complete.</p>}
    {(s.protection !== 'healthy' || (s.ended && !s.final)) && <p className="warning">
      {s.detail || 'Protection interrupted.'} {!s.final && 'No verified final checkpoint.'}</p>}
    {notice && <p className={notice.startsWith('Undo verified') ? 'success' : 'warning'} role="status">
      {notice}<button className="icon" aria-label="Dismiss" onClick={() => setNotice('')}><X /></button></p>}
    <div className="metrics">{metrics.map(({label, icon: Icon, value, unit}) =>
      <div key={label}>
        <div><Icon />{label}</div><strong>{value ?? '—'}</strong>
        {unit && value != null && <small>{unit}</small>}
        {unit && s.ended && <small>last sample</small>}
      </div>)}</div>
    {s.sample_error && <p className="warning">{s.sample_error}</p>}
    {!!summary?.released && <p className="warning">
      Storage cleanup released {summary.released} {summary.released === 1 ? 'checkpoint' : 'checkpoints'}.
      Affected file changes no longer support diffs or undo.</p>}
    <Timeline session={s} summary={summary} revision={revision}
      done={text => {setNotice(text); refresh()}} />
    {stop && <Dialog title={stop + ' ' + s.name + '?'} close={() => setStop(undefined)}>
      <section><p>{stop === 'Stop' ? 'Request graceful termination of the controlled process group.' :
        'Force termination skips process cleanup. Wait at least three seconds after requesting a graceful stop.'}</p>
        <code>Session #{s.id} · {s.root}</code></section>
      <footer><button onClick={() => setStop(undefined)}>Cancel</button>
        <button className="danger" disabled={controlling}
          onClick={() => control('stop?force=' + (stop === 'Force stop'))}>{stop}</button></footer>
    </Dialog>}
  </>
}

function Dashboard() {
  const [rows, setRows] = useState<Session[]>()
  const [selection, setSelection] = useState(Number(sessionStorage.selection))
  const [pages, paginate] = useState([newest])
  const [online, setOnline] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [help, setHelp] = useState(false)
  const [processes, setProcesses] = useState(false)
  const [storage, setStorage] = useState<number>()
  const [settings, setSettings] = useState<number>()
  const [catalog, setCatalog] = useState<Catalog>()
  const [launch, setLaunch] = useState<string>()
  const [menu, setMenu] = useState(false)
  const id = selection || rows?.[0]?.id || 0
  useEffect(() => {
    if (online && !catalog) {
      api<Catalog>('agents').then(setCatalog).catch(err => setError(err.message))
    }
  }, [online, catalog])
  useEffect(() => {
    let cancelled = false
    async function update() {
      try {
        const result = await api<Session[]>('sessions?limit=11&before=' + pages.at(-1))
        if (!cancelled) {setRows(result); setOnline(true)}
      } catch { if (!cancelled) setOnline(false) }
    }
    update()
    const timer = setInterval(update, 3000)
    return () => {cancelled = true; clearInterval(timer)}
  }, [pages])

  function select(number: number) {
    setSelection(number)
    setMenu(false)
    sessionStorage.selection = number
  }

  async function run() {
    setBusy(true)
    setError('')
    try {
      const row = await api<Session>('demo', {})
      paginate([newest])
      select(row.id)
    } catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }
  const demo = <button className="primary" disabled={busy || !online} onClick={run}><Play />Run demo</button>
  return <div className="layout">
    <aside className={menu ? 'open' : ''}>
      <Brand /><button className="icon dismiss" onClick={() => setMenu(false)} aria-label="Close sessions"><X /></button>
      <SessionList rows={rows || []} selected={id} select={select} pages={pages} paginate={paginate} />
      <button className="service rule-link" disabled={!online} onClick={() => {setSettings(id); setMenu(false)}}>
        <SlidersHorizontal />Alert rules<ChevronRight /></button>
      <button className="service" disabled={!online} onClick={() => {setStorage(id); setMenu(false)}}>
        <Database /><span>Local storage
          <small><i className={online ? 'running' : 'unknown'} />{online ? 'Connected' : 'Connecting…'}</small>
        </span><ChevronRight /></button>
    </aside>
    <div className="content">
      <header className="top">
        <button className="icon mobile" aria-label="Open sessions" onClick={() => setMenu(true)}><Menu /></button>
        <div className="crumb">Sessions {id > 0 && <><ChevronRight /><strong>Session #{id}</strong></>}</div>
        {catalog?.capabilities.discovery && <button className="browse" aria-label="External processes" title="External processes"
          onClick={() => setProcesses(true)}><Monitor /><span>Processes</span></button>}
        <button className="icon" aria-label="Help" onClick={() => setHelp(true)}><CircleHelp /></button>
        {id > 0 && <button className="demo" aria-label="Run demo" disabled={busy || !online} onClick={run}>
          <Play /><span>Run demo</span></button>}
        <button className="primary" disabled={busy || !online || !catalog} onClick={() => setLaunch('')}>
          <Plus />New session</button>
      </header>
      <main>
        {error && <p className="warning">{error}</p>}
        {!online && <p role="status">Connecting to the local service…</p>}
        {catalog && !catalog.capabilities.discovery &&
          <p role="status">macOS preview · Pause, resume and external process discovery require Linux.</p>}
        {id > 0 ? <SessionView key={id} id={id} canPause={!!catalog?.capabilities.pause} onControl={updated =>
          setRows(list => list?.map(row => row.id === updated.id ? updated : row))} /> : rows && <>
          {catalog && <div className="panel agents">
            <h3><Terminal />Local agents</h3>
            <AgentChoices catalog={catalog} choose={setLaunch} busy={busy || !online} />
            <small>{catalog.workspaces.length ? 'Select an agent to start a session. Login status is unchecked.' :
              'Choose New session for instructions on adding a CLI or approving a workspace.'}</small>
          </div>}
          <div className="intro">
            <div className="art"><Boxes /><ArrowRight /><FileDiff /><ArrowRight /><CircleCheck /></div>
            <h1>Review your first session</h1>
            <p>Watch a mock agent edit a temporary project. Compare file versions and undo a change.</p>
            {demo}<small>No AI account or API key required.</small>
          </div>
        </>}
      </main>
    </div>
    {catalog && launch !== undefined && <Launcher catalog={catalog} initial={launch}
      close={() => setLaunch(undefined)} started={number => {
      setLaunch(undefined)
      setError('')
      paginate([newest])
      select(number)
    }} />}
    {processes && <Processes scripts={catalog?.node_scripts} close={() => setProcesses(false)} />}
    {storage !== undefined && <Storage session={storage} close={() => setStorage(undefined)} />}
    {settings !== undefined && <RuleDialog session={settings} close={() => setSettings(undefined)} />}
    {help && <Dialog title="Using AgentLens" close={() => setHelp(false)}><section><Help /></section></Dialog>}
  </div>
}

function App() {
  const [ready, setReady] = useState<boolean>()
  const [message, setMessage] = useState('')
  useEffect(() => {
    const disconnect = () => setReady(false)
    window.addEventListener('disconnected', disconnect)
    const login = () => {
      setMessage('')
      connect().then(setReady).catch(err => {setMessage(err.message); disconnect()})
    }
    window.addEventListener('hashchange', login)
    login()
    return () => {
      window.removeEventListener('disconnected', disconnect)
      window.removeEventListener('hashchange', login)
    }
  }, [])
  if (ready === undefined) return null
  return ready ? <Dashboard /> : <div className="login">
    <Brand /><h1>Connect to your local service</h1>
    {message && <p role="alert">{message}</p>}
    <p>Run this command to open a new tab with a fresh sign-in link.</p>
    <code>{installedCLI} start</code>
    <p>Use the same data directory. Add <b>--no-browser</b> to print a private link valid for 60 seconds.</p>
    <details><summary>Running from source or Docker?</summary>
      <p>From the checkout, replace <b>agentlens-rewind</b> with <b>.venv/bin/python -m agentlens</b>.
        In the container, run <b>agentlens dashboard</b>.</p>
    </details>
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
