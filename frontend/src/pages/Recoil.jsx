import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { SeasonChart } from '../components/Charts.jsx'
import { ErrorBox, Loading, Tile } from '../components/common.jsx'

const n1 = (v) => (v == null ? '–' : Math.round(v * 10) / 10)

// Recoil (team 16311): the whole BIOBUZZ season in one place. Official data for every played match,
// with our video analysis attached to the matches that have a recording.
export default function Recoil() {
  const [d, setD] = useState(null)
  const [error, setError] = useState(null)
  const [metric, setMetric] = useState('score')
  useEffect(() => { api.recoil().then(setD).catch(setError) }, [])
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading />
  const s = d.summary, cov = d.coverage
  const played = d.rows.filter((r) => r.metrics.score != null)
  return (
    <>
      <div className="page-head">
        <div><h1>{d.name} · {d.team}</h1><div className="sub">{d.season}: {s.matches} played matches, {cov.with_video} with video, {cov.analyzed} analyzed</div></div>
        <a className="btn" href={api.recoilCsvUrl()} download="recoil-16311-biobuzz.csv">Download all data (CSV)</a>
      </div>
      {d.offline && <div className="alert warn"><span className="alert-icon">!</span><div>Couldn't reach FTCScout ({d.offline}); showing only what's stored on this computer.</div></div>}

      <div className="tiles">
        <Tile label="Record" value={`${s.wins}-${s.losses}${s.ties ? `-${s.ties}` : ''}`} sub={s.win_rate != null ? `${Math.round(s.win_rate * 100)}% wins` : ''} />
        <Tile label="Average score" value={n1(s.score?.avg)} sub={s.score ? `best ${s.score.best}, worst ${s.score.worst}` : ''} />
        <Tile label="Average auto" value={n1(s.auto?.avg)} sub={s.auto ? `best ${s.auto.best}` : ''} />
        <Tile label="Average TeleOp" value={n1(s.teleop?.avg)} sub={s.teleop ? `best ${s.teleop.best}` : ''} />
        <Tile label="Avg margin" value={n1(s.margin?.avg)} sub="our alliance minus opponents" />
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <div className="panel-head"><h2>Trend</h2>
          <select value={metric} onChange={(e) => setMetric(e.target.value)}>
            {d.metrics.filter((m) => played.some((r) => r.metrics[m.key] != null)).map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
          </select>
        </div>
        <SeasonChart rows={played} metric={metric} unit={d.metrics.find((m) => m.key === metric)?.unit || ''} />
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <h2>Events</h2>
        <table className="data"><thead><tr><th>Event</th><th className="r">Matches</th><th className="r">W-L</th><th className="r">Avg</th><th className="r">Auto</th><th className="r">TeleOp</th><th className="r">Rank</th><th className="r">OPR</th></tr></thead>
          <tbody>{d.events.map((e) => (
            <tr key={e.code}><td>{e.name}</td><td className="r">{e.matches}</td><td className="r">{e.wins}-{e.losses}</td><td className="r">{n1(e.avg_score)}</td>
              <td className="r">{n1(e.avg_auto)}</td><td className="r">{n1(e.avg_teleop)}</td><td className="r">{e.rank ?? '–'}</td><td className="r">{n1(e.opr)}</td></tr>))}</tbody></table>
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <h2>Where the points come from</h2>
        <table className="data"><thead><tr><th>Part of the match</th><th className="r">Average</th><th className="r">Best</th><th className="r">Worst</th><th className="r">Match-to-match spread</th></tr></thead>
          <tbody>{d.breakdown.map((b) => <tr key={b.key}><td>{b.label}</td><td className="r">{b.avg}</td><td className="r">{b.best}</td><td className="r">{b.worst}</td><td className="r">±{b.spread}</td></tr>)}</tbody></table>
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <h2>Every match</h2>
        <div className="small muted" style={{ marginBottom: 8 }}>Official numbers for all matches. The last columns come from our video analysis, and only exist where there's a recording.</div>
        <div style={{ overflowX: 'auto' }}>
          <table className="data"><thead><tr><th>Event</th><th>Match</th><th>Side</th><th>Partner(s)</th><th className="r">Score</th><th className="r">Opp</th><th className="r">Auto</th><th className="r">TeleOp</th><th className="r">Park</th><th>Video</th><th className="r">Live at auto end</th><th className="r">Live at buzzer</th></tr></thead>
            <tbody>{d.rows.map((r) => {
              const m = r.metrics, v = r.video, live = v?.live
              return (
                <tr key={r.key}><td>{r.event}</td><td>{r.match}</td><td>{r.alliance}</td><td>{r.partners.join(', ') || '–'}</td>
                  <td className="r"><b>{m.score ?? '–'}</b></td><td className="r">{m.opp_score ?? '–'}</td><td className="r">{m.auto_points ?? '–'}</td>
                  <td className="r">{m.teleop_points ?? '–'}</td><td className="r">{m.park_endgame ?? '–'}</td>
                  <td>{r.match_id ? <Link to={`/matches/${r.match_id}`}>{r.analyzed ? 'Analyzed' : v?.status || 'Open'}</Link> : <span className="muted">no video</span>}</td>
                  <td className="r">{live ? (live[`${r.alliance}_auto`] ?? '–') : '–'}</td>
                  <td className="r">{live ? (live[r.alliance] ?? '–') : '–'}</td></tr>)
            })}</tbody></table>
        </div>
        {cov.missing_video.length > 0 && <div className="small muted" style={{ marginTop: 8 }}>No recording yet for: {cov.missing_video.join(', ')}. Drop the videos on the Season page and they are matched and analyzed automatically.</div>}
      </div>

      <div className="grid-2" style={{ marginTop: 16, display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(320px,1fr))', gap: 16 }}>
        <div className="panel"><h2>Alliance partners</h2>
          <table className="data"><thead><tr><th>Team</th><th className="r">Matches</th><th className="r">Wins</th><th className="r">Avg alliance score</th></tr></thead>
            <tbody>{d.partners.map((p) => <tr key={p.team}><td><Link to={`/teams/${p.team}`}>{p.team}</Link></td><td className="r">{p.matches}</td><td className="r">{p.wins}</td><td className="r">{p.avg_score}</td></tr>)}</tbody></table></div>
        <div className="panel"><h2>Opponents faced</h2>
          <table className="data"><thead><tr><th>Team</th><th className="r">Matches</th><th className="r">Our wins</th><th className="r">Our avg score</th></tr></thead>
            <tbody>{d.opponents.map((p) => <tr key={p.team}><td>{p.team}</td><td className="r">{p.matches}</td><td className="r">{p.wins}</td><td className="r">{p.avg_score}</td></tr>)}</tbody></table></div>
      </div>
    </>
  )
}
