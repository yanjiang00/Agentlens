import { useState } from 'react'
import { ArrowRight, Check, Folder, Play, Terminal } from 'lucide-react'
import { api, installedCLI, type Session } from './api'
import { Dialog } from './dialogs'

export type Catalog = {
  capabilities: {pause: boolean, discovery: boolean}
  agents: {id: string, name: string, path: string | null}[]
  workspaces: string[]
  node_scripts: string[] | null
}
type Launch = {id: string, name: string, root: string, argv: string[], capture_output: boolean}

export function AgentChoices({catalog, agent, busy, choose}: {
  catalog: Catalog, agent?: string, busy: boolean, choose: (key: string) => void
}) {
  return <div className="choices" role="group" aria-label="Local agent">
    {catalog.agents.map(item => <button key={item.id} aria-pressed={agent == null ? undefined : item.id === agent}
      disabled={!item.path || busy} onClick={() => choose(item.id)}>
      {item.name}{item.id === agent && <Check />}
      <small>{item.path ? 'Detected' : 'Not found'}</small>
    </button>)}
  </div>
}

export function Launcher({catalog, initial, close, started}: {
  catalog: Catalog, initial: string, close: () => void, started: (id: number) => void
}) {
  const [agent, setAgent] = useState(initial || catalog.agents.find(item => item.path)?.id || '')
  const [workspace, setWorkspace] = useState(catalog.workspaces[0] || '')
  const [prompt, setPrompt] = useState('')
  const [capture, setCapture] = useState(false)
  const [plan, setPlan] = useState<Launch>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function advance() {
    setBusy(true)
    setError('')
    try {
      if (!plan) {
        setPlan(await api<Launch>('launch-plans', {agent, workspace, prompt, capture_output: capture}))
      } else {
        const session = await api<Session>('launch-plans/' + plan.id + '/execute', {confirm: true, prompt})
        started(session.id)
      }
    } catch (err) {
      setPlan(undefined)
      setError((err as Error).message)
    } finally { setBusy(false) }
  }

  const selected = catalog.agents.find(item => item.id === agent)
  const available = Boolean(agent && workspace)
  return <Dialog title={plan ? 'Review launch' : 'New session'} close={() => !busy && close()}>
    <section className="launcher" key={plan?.id || 'edit'}>
      {error && <p className="warning" role="alert">{error}</p>}
      {plan ? <>
        <h3><Folder />Working directory</h3>
        <code>{plan.root}</code>
        <h3><Terminal />{plan.name} arguments</h3>
        <code>{JSON.stringify(plan.argv, null, 2)}</code>
        <p className="warning">This agent can change files and use your existing account or paid quota.
          It runs with the service’s permissions. The workspace does not isolate it.</p>
        <p><strong>{plan.capture_output ? 'Output shared with all connected dashboards.' :
          'Terminal output will be discarded.'}</strong> Confirm within 60 seconds.</p>
      </> : <>
        <strong>Local agent</strong>
        <AgentChoices catalog={catalog} agent={agent} busy={busy} choose={setAgent} />
        {selected && <div className="binary"><Terminal />{selected.path}</div>}
        <details open={!available}>
          <summary>Add an agent or workspace</summary>
          <p>Finish active sessions and restart the service with a trusted project.
            Repeat <b>--allow-workspace</b> for more projects. All connected tabs share access.</p>
          <code>{installedCLI} start --allow-workspace /path/to/project</code>
          <p>From source, replace <b>agentlens-rewind</b> with <b>.venv/bin/python -m agentlens</b>.</p>
          <p>Install the CLI on the service host or add an executable path to that command.
            Use codex, claude or gemini. Detection does not check login.</p>
          <code>--agent-path gemini=/absolute/path/to/gemini</code>
        </details>
        {available && <>
          <label>Workspace
            <select disabled={busy} value={workspace} onChange={event => setWorkspace(event.target.value)}>
              {catalog.workspaces.map(path => <option key={path}>{path}</option>)}
            </select>
          </label>
          <label>Task
            <textarea rows={4} maxLength={4000} disabled={busy} value={prompt}
              placeholder="Describe the file changes you want the agent to make…"
              onChange={event => setPrompt(event.target.value)} />
          </label>
          <small>Keep secrets out of the task. It appears in process arguments and may be sent to your provider.</small>
          <label className="capture"><input type="checkbox" checked={capture} disabled={busy}
            onChange={event => setCapture(event.target.checked)} />Show live output</label>
          <small>All connected dashboards can read recent output in memory. It may contain secrets.</small>
        </>}
      </>}
    </section>
    <footer>
      <button disabled={busy} onClick={() => plan ? setPlan(undefined) : close()}>{plan ? 'Back' : 'Cancel'}</button>
      {available && <button className="primary" disabled={busy || !prompt.trim()} onClick={advance}>
        {plan ? <><Play />{busy ? 'Starting…' : 'Start session'}</> : <>Review launch<ArrowRight /></>}
      </button>}
    </footer>
  </Dialog>
}
