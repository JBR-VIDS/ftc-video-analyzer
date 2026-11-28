import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, uploadVideo } from '../api.js'
import { ErrorBox } from '../components/common.jsx'

export default function NewMatch() {
  const navigate = useNavigate()
  const [seasons, setSeasons] = useState(null)
  const [form, setForm] = useState({
    team_number: '', team_name: '', competition_name: '', match_label: '', alliance: 'red', season_key: '', notes: '',
  })
  const [file, setFile] = useState(null)
  const [progress, setProgress] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.seasons().then((s) => { setSeasons(s); setForm((f) => ({ ...f, season_key: s.default })) }).catch(setError)
  }, [])

  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value })

  async function submit(e) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const match = await api.createMatch({
        ...form,
        team_number: Number(form.team_number),
        team_name: form.team_name || null,
        competition_name: form.competition_name || null,
        notes: form.notes || null,
      })
      if (file) {
        setProgress(0)
        try {
          await uploadVideo(match.id, file, setProgress)
        } catch (err) {
          // The match exists; send them to it so they can retry the upload there.
          navigate(`/matches/${match.id}`, { state: { uploadError: err.message } })
          return
        }
      }
      navigate(`/matches/${match.id}`)
    } catch (err) {
      setError(err)
      setBusy(false)
      setProgress(null)
    }
  }

  return (
    <div style={{ maxWidth: 640 }}>
      <div className="page-head">
        <div>
          <h1>New match</h1>
          <div className="sub">One match, one robot. Identify teams by number only, no student names.</div>
        </div>
      </div>
      <form className="panel grid" onSubmit={submit}>
        <ErrorBox error={error} />
        <div className="grid grid-2">
          <label className="field">Team number
            <input type="number" min="1" max="99999" required value={form.team_number}
              onChange={set('team_number')} placeholder="16311" autoFocus />
          </label>
          <label className="field">Team name <span className="hint">optional</span>
            <input value={form.team_name} onChange={set('team_name')} maxLength={80} />
          </label>
          <label className="field">Match
            <input required value={form.match_label} onChange={set('match_label')} placeholder="Q12" maxLength={40} />
          </label>
          <label className="field">Alliance
            <select value={form.alliance} onChange={set('alliance')}>
              <option value="red">Red</option>
              <option value="blue">Blue</option>
            </select>
          </label>
          <label className="field">Competition <span className="hint">optional</span>
            <input value={form.competition_name} onChange={set('competition_name')} placeholder="League Meet 2" maxLength={120} />
          </label>
          <label className="field">Season
            <select value={form.season_key} onChange={set('season_key')}>
              {seasons?.seasons.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
            </select>
          </label>
        </div>
        <label className="field">Notes <span className="hint">optional</span>
          <textarea rows={2} value={form.notes} onChange={set('notes')} maxLength={2000} />
        </label>
        <label className="field">Match video <span className="hint">MP4 (H.264) plays everywhere. You can also add it later.</span>
          <input type="file" accept="video/*,.mp4,.mov,.webm,.m4v,.mkv"
            onChange={(e) => setFile(e.target.files[0] || null)} />
        </label>
        {progress != null && (
          <div>
            <div className="small muted">Uploading… {Math.round(progress * 100)}%</div>
            <div className="progress"><div style={{ width: `${progress * 100}%` }} /></div>
          </div>
        )}
        <div className="row">
          <button className="btn btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Create match'}</button>
          <button type="button" className="btn btn-ghost" onClick={() => navigate(-1)}>Cancel</button>
        </div>
      </form>
    </div>
  )
}
