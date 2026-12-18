import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api.js'
import { AllianceBadge, ErrorBox, Loading, Tile } from '../components/common.jsx'

export default function Dashboard() {
  const [matches, setMatches] = useState(null)
  const [teams, setTeams] = useState([])
  const [teamFilter, setTeamFilter] = useState('')
  const [error, setError] = useState(null)
  const navigate = useNavigate()

  useEffect(() => {
    let stop = false
    let timer
    const load = () => Promise.all([api.matches(), api.teams()])
      .then(([m, t]) => {
        if (stop) return
        setMatches(m); setTeams(t)
        // Keep refreshing while the app is still analyzing something.
        if (m.some((x) => x.analysis_status === 'queued' || x.analysis_status === 'running')) timer = setTimeout(load, 3000)
      })
      .catch((e) => !stop && setError(e))
    load()
    return () => { stop = true; clearTimeout(timer) }
  }, [])

  if (error) return <ErrorBox error={error} />
  if (!matches) return <Loading />

  if (matches.length === 0) {
    return (
      <div className="panel empty">
        <h2>Analyze your first match</h2>
        <div className="muted">Use footage you have permission to analyze.</div>
        <div className="steps">
          <div><b>1</b> Record with the phone app (or upload a video here)</div>
          <div><b>2</b> That's it: the video uploads and is analyzed automatically</div>
          <div><b>3</b> Open the report when the status says "Analyzed"</div>
          <div><b>4</b> Optional: correct anything by hand in the tagging view</div>
        </div>
        <div className="row" style={{ justifyContent: 'center' }}>
          <Link to="/phone" className="btn">Pair the phone recorder</Link>
          <Link to="/matches/new" className="btn btn-primary">Upload a video</Link>
        </div>
      </div>
    )
  }

  const shown = teamFilter ? matches.filter((m) => String(m.team_number) === teamFilter) : matches
  const tagged = matches.filter((m) => m.action_count > 0).length
  const needsWork = matches.filter((m) => !m.has_video || m.analysis_status === 'failed')

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <div className="sub">Every match you've recorded, newest first.</div>
        </div>
        <div className="row">
          <Link to="/phone" className="btn">Pair phone</Link>
          <Link to="/matches/new" className="btn btn-primary">New match</Link>
        </div>
      </div>

      <div className="tiles" style={{ marginBottom: 16 }}>
        <Tile label="Matches" value={matches.length} sub={`${tagged} tagged`} />
        <Tile label="Teams" value={teams.length} />
        <Tile label="Tagged actions" value={matches.reduce((n, m) => n + m.action_count, 0)} />
        <Tile label="Need attention" value={needsWork.length} sub="no video or analysis failed" />
      </div>

      <div className="panel">
        <div className="panel-head">
          <h2>Matches</h2>
          <select className="compact" value={teamFilter} onChange={(e) => setTeamFilter(e.target.value)}
            aria-label="Filter by team">
            <option value="">All teams</option>
            {teams.map((t) => <option key={t.number} value={t.number}>{t.number}</option>)}
          </select>
        </div>
        <table className="data">
          <thead>
            <tr>
              <th>Team</th><th>Match</th><th>Competition</th><th>Alliance</th>
              <th className="r">Tags</th><th>Status</th><th></th>
            </tr>
          </thead>
          <tbody>
            {shown.map((m) => (
              <tr key={m.id} className="clickable" onClick={() => navigate(`/matches/${m.id}`)}>
                <td><strong>{m.team_number}</strong>{m.team_name ? <span className="muted"> {m.team_name}</span> : null}</td>
                <td>{m.match_label}{m.source === 'phone' && <span className="badge" style={{ marginLeft: 6 }} title="Recorded with the phone app">phone</span>}</td>
                <td className="muted">{m.competition_name || '–'}</td>
                <td><AllianceBadge alliance={m.alliance} /></td>
                <td className="r">{m.action_count}</td>
                <td className="small">
                  {!m.has_video ? <span className="muted">No video</span>
                    : m.analysis_status === 'queued' ? <span className="muted">⏳ Waiting to analyze</span>
                    : m.analysis_status === 'running' ? <span className="muted">⏳ Analyzing: {m.analysis_stage}</span>
                    : m.analysis_status === 'failed' ? <span style={{ color: 'var(--critical)' }}>Analysis failed</span>
                    : m.analysis_status === 'done' && m.action_count === 0 ? <span style={{ color: 'var(--good)' }}>Analyzed</span>
                    : m.start_offset == null ? <span style={{ color: 'var(--warning)' }}>Set match start</span>
                    : m.action_count === 0 ? <span className="muted">Ready to tag</span>
                    : <span style={{ color: 'var(--good)' }}>Tagged</span>}
                </td>
                <td className="r">
                  <Link to={`/matches/${m.id}/report`} onClick={(e) => e.stopPropagation()}
                    className="btn btn-sm btn-ghost">Report</Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
