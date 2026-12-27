import { useEffect, useState } from 'react'
import { Check, RotateCcw } from 'lucide-react'
import { api } from './api'
import { Dialog } from './dialogs'

const fields = [
  ['file_burst', 'Many files changed', 'Distinct paths', 'Within'],
  ['repeated_failure', 'Repeated tool failures', 'Failures', 'Within'],
  ['possible_loop', 'Possible tool loop', 'Calls', 'Within'],
  ['high_cpu', 'Sustained CPU usage', '% of one core', 'For'],
  ['high_memory', 'Sustained memory usage', 'MiB of RSS', 'For'],
] as const

type Name = typeof fields[number][0]
type Rule = {enabled: boolean, threshold: number, seconds: number}
type Settings = Record<Name, Rule> & {cooldown: number}
type Snapshot = {settings: Settings, revision: number}
type Range = [number, number]
type Report = Snapshot & {
  defaults: Settings, limits: Record<Name | 'seconds' | 'cooldown', Range>, session: Snapshot | null
}

function Numeric({label, unit, value, range, disabled, change}: {
  label: string, unit: string, value: number, range: Range, disabled: boolean, change: (n: number) => void
}) {
  const valid = Number.isInteger(value) && value >= range[0] && value <= range[1]
  return <label className="numeric">
    <span>{unit}</span>
    <input aria-label={label} type="number" disabled={disabled} min={range[0]} max={range[1]} required
      value={Number.isNaN(value) ? '' : value} aria-invalid={!valid}
      onChange={event => change(event.currentTarget.valueAsNumber)} />
    {!valid && <small>Use {range[0]}–{range[1]}</small>}
  </label>
}

export function RuleDialog({session, history = false, close}: {
  session: number, history?: boolean, close: () => void
}) {
  const [report, setReport] = useState<Report>()
  const [draft, setDraft] = useState<Settings>()
  const [past, setPast] = useState(history)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const path = 'alert-rules'

  async function load() {
    setError('')
    setBusy(true)
    setSaved(false)
    try {
      const current = await api<Report>(path + (session ? '?session_id=' + session : ''))
      setReport(current)
      setDraft(current.settings)
    } catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }
  useEffect(() => { void load() }, [session])
  function edit(settings: Settings) {
    setSaved(false)
    setDraft(settings)
  }
  async function save() {
    if (!report || !draft || past) return
    setBusy(true)
    setError('')
    try {
      const updated = await api<Report>(path, {revision: report.revision, settings: draft})
      setReport({...updated, session: report.session})
      setDraft(updated.settings)
      setSaved(true)
    } catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }

  const settings = past ? report?.session?.settings : draft
  const changed = JSON.stringify(report?.settings) !== JSON.stringify(draft)
  const locked = past || busy
  return <Dialog title="Alert rules" close={() => !busy && close()}>
    <section className="rules">
      {session > 0 && <div className="rule-tabs">
        <button aria-pressed={!past} onClick={() => setPast(false)}>New sessions</button>
        <button aria-pressed={past} onClick={() => setPast(true)}>Session #{session}</button>
      </div>}
      {past ? <p>These are the rules recorded at launch. They stay fixed for this session.</p> :
        <p>Changes apply to future sessions in this local store. Tool alerts require the MCP proxy.</p>}
      {report && settings ? <form id="alert-settings" onSubmit={event => {event.preventDefault(); void save()}}>
        {fields.map(([name, title, unit, duration]) => {
          const rule = settings[name]
          const update = (patch: Partial<Rule>) => edit({...settings, [name]: {...rule, ...patch}})
          return <div key={name} className="rule-line">
            <label className="rule-toggle">
              <input type="checkbox" checked={rule.enabled} disabled={locked}
                onChange={event => update({enabled: event.target.checked})} />
              {title}
            </label>
            <Numeric label={title + ' threshold'} unit={unit} range={report.limits[name]}
              value={rule.threshold} disabled={locked} change={threshold => update({threshold})} />
            <Numeric label={title + ' seconds'} unit={duration + ' (s)'} range={report.limits.seconds}
              value={rule.seconds} disabled={locked} change={seconds => update({seconds})} />
          </div>
        })}
        <div className="rule-line cooldown">
          <div><strong>Cooldown</strong><small>Minimum gap between alerts from the same rule.</small></div>
          <Numeric label="Cooldown seconds" unit="Seconds" range={report.limits.cooldown}
            value={settings.cooldown} disabled={locked} change={cooldown => edit({...settings, cooldown})} />
        </div>
      </form> : report && past ? <p className="warning">No rule settings were recorded for this session.</p> :
        busy && <p>Loading rules…</p>}
    </section>
    {error && <div className="rule-message warning" role="alert">{error}
      <button disabled={busy} onClick={load}>Reload</button></div>}
    {saved && !past && <div className="rule-message success" role="status">Saved for new sessions.</div>}
    <footer>
      {!past && report && <button className="defaults" disabled={busy} onClick={() => edit(report.defaults)}>
        <RotateCcw />Defaults</button>}
      <button disabled={busy} onClick={close}>{changed ? 'Discard' : 'Close'}</button>
      {!past && <button className="primary" type="submit" form="alert-settings" disabled={busy || !changed}>
        <Check />Save rules</button>}
    </footer>
  </Dialog>
}
