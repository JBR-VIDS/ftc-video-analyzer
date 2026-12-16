import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { SeasonChart } from '../components/Charts.jsx'
import { ErrorBox, Loading, Tile } from '../components/common.jsx'

const VERDICT = {
  improving: { text: 'Improving', color: 'var(--good)' },
  declining: { text: 'Declining', color: 'var(--critical)' },
  steady: { text: 'Steady', color: 'var(--text-muted)' },
  info: { text: '', color: 'var(--text-muted)' },
}
const HEADLINE = ['score', 'auto_points', 'teleop_points', 'win', 'penalties_given']
const fmt = (v, unit) => (v == null ? '–' : unit === '' && v <= 1 && v >= 0 && Number.isFinite(v) ? v : `${Math.round(v * 10) / 10}`)

export default function Season() {
  const [settings, setSettings] = useState(null)
  const [data, setData] = useState(null)
  const [queue, setQueue] = useState({})
  const [metric, setMetric] = useState('score')
  const [error, setError] = useState(null)
  const [sent, setSent] = useState(null)
  const [dragging, setDragging] = useState(false)
  const fileInput = useRef(null)

  const load = useCallback(async () => {
    const [s, q] = await Promise.all([api.settings(), api.queue()])
    setSettings(s); setQueue(q)
    if (s.team) setData(await api.overview(s.team))
    return q
  }, [])

  useEffect(() => {
    let stop = false
    let timer
    const tick = async () => {
      try {
        const q = await load()
        if (!stop && (q.queued || q.running)) timer = setTimeout(tick, 3000)
      } catch (e) { if (!stop) setError(e) }
    }
    tick()
    return () => { stop = true; clearTimeout(timer) }
  }, [load, sent])

  async function send(files) {
    const vids = [...files].filter((f) => f.type.startsWith('video/') || /\.(mp4|mov|m4v|webm|mkv)$/i.test(f.name))
    if (!vids.length) return setError(new Error('Those aren\'t video files.'))
    setError(null)
    setSent({ busy: true, count: vids.length })
    try { setSent({ ...(await api.inboxUpload(vids)), busy: false }) } catch (e) { setError(e); setSent(null) }
  }

  if (error && !settings) return <ErrorBox error={error} />
  if (!settings) return <Loading />
  if (settings.needs_setup) return <Setup onDone={load} />

  const working = (queue.queued || 0) + (queue.running || 0)
  const g = data?.growth || {}
  const rows = data?.rows || []
  const picked = data?.metrics?.find((m) => m.key === metric)
  const groups = [...new Set((data?.metrics || []).map((m) => m.group))]

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Team {settings.team}{data?.team_name ? ` · ${data.team_name}` : ''}</h1>
          <div className="sub">Season progress{data ? ` · ${data.counts.matches} matches, ${data.counts.analyzed} with video analysis` : ''}</div>
        </div>
        <div className="row">
          <Link to="/matches" className="btn btn-ghost">All matches</Link>
          <button className="btn btn-primary" onClick={() => fileInput.current.click()}>Add match videos</button>
          <input ref={fileInput} type="file" multiple accept="video/*" hidden onChange={(e) => { send(e.target.files); e.target.value = '' }} />
        </div>
      </div>

      <ErrorBox error={error} />
      <div className={`dropzone${dragging ? ' over' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }} onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); send(e.dataTransfer.files) }}>
        {sent?.busy ? <>Uploading {sent.count} video(s)…</>
          : working ? <>⏳ Analyzing {working} video{working > 1 ? 's' : ''}… you can leave this page; it keeps going.</>
          : <><b>Drop match videos here.</b> That's all: the match, alliance and event are found automatically, and the results show up below.
            <div className="small muted" style={{ marginTop: 4 }}>Or copy them into <span className="mono">{settings.watch_dir}</span> and they import by themselves.</div></>}
        {sent?.results?.filter((r) => !r.ok).map((r) => <div key={r.name} className="small" style={{ color: 'var(--critical)' }}>{r.name}: {r.error}</div>)}
      </div>

      {data?.offline && (
        <div className="alert" style={{ marginTop: 12 }}><span className="alert-icon">!</span>
          <div>Couldn't reach FTCScout right now, so official results and season history are missing. They fill in by themselves when this computer is online.</div></div>
      )}

      {!data ? <Loading /> : rows.length === 0 ? (
        <div className="panel empty" style={{ marginTop: 16 }}>
          <h2>No matches yet</h2>
          <div>Drop your first match video above. Once the season has official matches on FTCScout, your history appears here even without videos.</div>
        </div>
      ) : (
        <>
          <div className="tiles" style={{ marginTop: 16 }}>
            {HEADLINE.filter((k) => g[k]).map((k) => {
              const x = g[k]; const v = VERDICT[x.verdict]
              const pct = k === 'win'
              return (
                <button key={k} className={`tile tile-btn${metric === k ? ' active' : ''}`} onClick={() => setMetric(k)}>
                  <div className="tile-label">{pct ? 'Win rate' : x.label}</div>
                  <div className="tile-value">{pct ? `${Math.round(x.late * 100)}%` : fmt(x.late)}</div>
                  <div className="tile-sub" style={{ color: v.color }}>
                    {pct ? `was ${Math.round(x.early * 100)}%` : `was ${fmt(x.early)}`} · {v.text}
                  </div>
                </button>
              )
            })}
            {Object.keys(g).length === 0 && <Tile label="Growth" value="–" sub="needs 4+ matches" />}
          </div>

          <div className="panel" style={{ marginTop: 16 }}>
            <div className="panel-head">
              <h2>{picked?.label || 'Metric'} over the season</h2>
              <select className="compact" value={metric} onChange={(e) => setMetric(e.target.value)} aria-label="Metric">
                {groups.map((grp) => (
                  <optgroup key={grp} label={grp}>
                    {data.metrics.filter((m) => m.group === grp).map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
                  </optgroup>
                ))}
              </select>
            </div>
            <SeasonChart rows={rows} metric={metric} unit={picked?.unit ? ` ${picked.unit}` : ''}
              compare={metric === 'score' ? { key: 'opp_score', label: 'Opponents' } : null} />
            {g[metric] && (
              <div className="small muted">
                First half average {fmt(g[metric].early)} → second half {fmt(g[metric].late)} ({g[metric].delta > 0 ? '+' : ''}{fmt(g[metric].delta)}) ·
                {' '}{g[metric].slope_per_match > 0 ? '+' : ''}{Math.round(g[metric].slope_per_match * 10) / 10} per match · best {fmt(g[metric].best)} · dotted lines mark a new event
              </div>
            )}
            {!g[metric] && <div className="small muted">Growth needs at least 4 matches with this number.</div>}
          </div>

          <div className="panel" style={{ marginTop: 16 }}>
            <div className="panel-head"><h2>Events</h2>
              {data.season_rank?.tot && <span className="small muted">Season rank by points: #{data.season_rank.tot.rank} of {data.season_rank.count}</span>}</div>
            <table className="data">
              <thead><tr><th>Event</th><th className="r">Rank</th><th className="r">W-L</th><th className="r">Avg score</th><th className="r">Auto</th><th className="r">TeleOp</th><th className="r">OPR</th><th className="r">Videos</th></tr></thead>
              <tbody>
                {data.events.map((e) => (
                  <tr key={e.code}>
                    <td>{e.name}<div className="small muted">{e.start}</div></td>
                    <td className="r">{e.rank ?? '–'}</td><td className="r">{e.wins}-{e.losses}</td>
                    <td className="r">{e.avg_score ?? '–'}</td><td className="r">{e.avg_auto ?? '–'}</td><td className="r">{e.avg_teleop ?? '–'}</td>
                    <td className="r">{e.opr != null ? Math.round(e.opr * 10) / 10 : '–'}</td><td className="r">{e.recorded}/{e.matches}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="small muted" style={{ marginTop: 6 }}>OPR = FTCScout's estimate of how many points your team adds to an alliance.</div>
          </div>

          <div className="panel" style={{ marginTop: 16 }}>
            <div className="panel-head"><h2>Matches</h2></div>
            <table className="data">
              <thead><tr><th>Match</th><th>Event</th><th>Result</th><th className="r">Auto</th><th className="r">TeleOp</th><th>Partners</th><th></th></tr></thead>
              <tbody>
                {[...rows].reverse().map((r) => (
                  <tr key={r.key}>
                    <td><strong>{r.match}</strong> <span className={`badge ${r.alliance}`}>{r.alliance === 'red' ? 'Red' : 'Blue'}</span></td>
                    <td className="muted">{r.event || '–'}</td>
                    <td>{r.metrics.score != null
                      ? <><b style={{ color: r.metrics.win === 1 ? 'var(--good)' : r.metrics.win === 0 ? 'var(--critical)' : 'inherit' }}>{r.metrics.win === 1 ? 'W' : r.metrics.win === 0 ? 'L' : 'T'}</b> {r.metrics.score}–{r.metrics.opp_score}</>
                      : '–'}</td>
                    <td className="r">{r.metrics.auto_points ?? '–'}</td><td className="r">{r.metrics.teleop_points ?? '–'}</td>
                    <td className="muted small">{r.partners.join(', ') || '–'}</td>
                    <td className="r">{r.match_id
                      ? <Link to={`/matches/${r.match_id}/report`} className="btn btn-sm btn-ghost">{r.analyzed ? 'Analysis' : 'Analyzing…'}</Link>
                      : <span className="small muted">no video</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  )
}

function Setup({ onDone }) {
  const [team, setTeam] = useState('')
  const [err, setErr] = useState(null)
  const save = async (e) => {
    e.preventDefault()
    try { await api.saveSettings({ our_team: Number(team) }); await onDone() } catch (x) { setErr(x) }
  }
  return (
    <div className="panel empty" style={{ maxWidth: 480, margin: '40px auto' }}>
      <h2>Welcome. What's your team number?</h2>
      <div className="muted" style={{ marginBottom: 14 }}>That's the only setup. Videos you add are matched to your team's official matches automatically.</div>
      <form onSubmit={save} className="row" style={{ justifyContent: 'center' }}>
        <input autoFocus inputMode="numeric" placeholder="e.g. 16311" value={team} onChange={(e) => setTeam(e.target.value.replace(/\D/g, ''))} style={{ width: 140 }} />
        <button className="btn btn-primary" disabled={!team}>Start</button>
      </form>
      <ErrorBox error={err} />
    </div>
  )
}
