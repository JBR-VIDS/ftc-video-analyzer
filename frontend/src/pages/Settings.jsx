import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { ErrorBox, Loading } from '../components/common.jsx'

export default function Settings() {
  const [s, setS] = useState(null)
  const [team, setTeam] = useState('')
  const [dir, setDir] = useState('')
  const [key, setKey] = useState('')
  const [msg, setMsg] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => { api.settings().then((x) => { setS(x); setTeam(x.team ?? ''); setDir(x.watch_dir) }).catch(setError) }, [])
  if (!s) return error ? <ErrorBox error={error} /> : <Loading />
  const save = async () => {
    try {
      const next = await api.saveSettings({ our_team: Number(team) || undefined, watch_dir: dir, ...(key !== '' ? { anthropic_key: key.trim() } : {}) })
      setS(next); setKey(''); setMsg('Saved.'); setError(null)
    } catch (e) { setError(e); setMsg(null) }
  }
  return (
    <>
      <div className="page-head"><div><h1>Settings</h1><div className="sub">Team number, video folder, and an optional Claude key.</div></div></div>
      <ErrorBox error={error} />
      <div className="panel">
        <label className="small muted">Your team number</label>
        <div><input inputMode="numeric" value={team} onChange={(e) => setTeam(e.target.value.replace(/\D/g, ''))} style={{ width: 140 }} /></div>
        <label className="small muted" style={{ display: 'block', marginTop: 14 }}>Video inbox folder: new videos copied here are imported and analyzed automatically</label>
        <input value={dir} onChange={(e) => setDir(e.target.value)} className="mono" />
        <label className="small muted" style={{ display: 'block', marginTop: 14 }}>
          Claude API key (optional): double-checks the scoreboard readings. Only small crops of the scoreboard screen are sent, never whole frames. {s.has_anthropic_key ? '✓ A key is saved.' : 'No key saved.'}
        </label>
        <input type="password" autoComplete="off" placeholder={s.has_anthropic_key ? 'Saved. Paste a new key to replace it' : 'sk-ant-…'} value={key} onChange={(e) => setKey(e.target.value)} className="mono" />
        {s.has_anthropic_key && <button className="btn btn-sm" style={{ marginTop: 6 }} onClick={async () => { setS(await api.saveSettings({ anthropic_key: '' })); setMsg('Key removed.') }}>Remove key</button>}
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn btn-primary" onClick={save}>Save</button>{msg && <span className="small" style={{ color: 'var(--good)' }}>{msg}</span>}
        </div>
      </div>
      <div className="panel" style={{ marginTop: 16 }}>
        <h2>Maintenance</h2>
        <div className="small muted" style={{ marginBottom: 8 }}>After updating the app, re-run the analysis on every video so old matches get the newest measurements.</div>
        <div className="row">
          <button className="btn" onClick={async () => { const r = await api.rerunAll(); setMsg(`Re-analyzing ${r.queued} video(s).`) }}>Re-analyze all videos</button>
          <a className="btn" href={api.allJsonUrl()} download="ftc-analyzer-export.json">Export all data</a>
        </div>
      </div>
    </>
  )
}
