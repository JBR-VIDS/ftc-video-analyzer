import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { CycleChart } from '../components/Charts.jsx'
import { AllianceBadge, CaptureWarning, ErrorBox, Loading, SourceBadge, StatTiles, Warnings } from '../components/common.jsx'
import AnalysisPanel from '../components/Analysis.jsx'
import Timeline from '../components/Timeline.jsx'
import { eventTypeMap, fmtNum, fmtPct, fmtSec, fmtTime, periodAt, periodLabel } from '../util.js'

export default function Report() {
  const { id } = useParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    (async () => {
      const match = await api.match(id)
      const [season, actions, stats] = await Promise.all([api.season(match.season_key), api.actions(id), api.stats(id)])
      setData({ match, season, actions, stats })
    })().catch(setError)
  }, [id])

  if (error) return <ErrorBox error={error} />
  if (!data) return <Loading />
  const { match, season, actions, stats } = data
  const types = eventTypeMap(season)
  const offset = match.start_offset
  const periodRows = [
    ...season.periods.filter((p) => p.active).map((p) => ({ label: p.label, s: stats.by_period[p.key] })),
    { label: 'Whole match', s: stats.overall },
  ]

  return (
    <div className="report">
      <div className="page-head">
        <div>
          <div className="small muted">Match report</div>
          <div className="row">
            <h1>Team {match.team_number} · {match.match_label}</h1>
            <AllianceBadge alliance={match.alliance} />
          </div>
          <div className="sub">{match.competition_name || 'No competition'} · {season.name} · {stats.tag_count} tagged actions</div>
        </div>
        <div className="row no-print">
          <Link to={`/matches/${id}`} className="btn btn-ghost">Back to tagging</Link>
          <a className="btn" href={api.csvUrl(id)}>CSV</a>
          <a className="btn" href={api.jsonUrl(id)} download={`match${id}.json`}>JSON</a>
          <button className="btn btn-primary" onClick={() => window.print()}>Print / PDF</button>
        </div>
      </div>

      {stats.warnings.length > 0 && <div style={{ marginBottom: 16 }}><Warnings items={stats.warnings} /></div>}
      {match.camera_moved && <div style={{ marginBottom: 16 }}><CaptureWarning match={match} /></div>}

      <StatTiles stats={stats} />

      <AnalysisPanel matchId={id} matchLength={season.periods[season.periods.length - 1].end} />

      <div className="panel" style={{ marginTop: 16 }}>
        <div className="panel-head"><h2>Timeline</h2></div>
        <Timeline season={season} actions={actions} offset={offset} duration={null} currentTime={null} />
        <div className="legend" style={{ marginTop: 10 }}>
          {season.event_types.filter((et) => stats.overall.counts[et.key] > 0).map((et) => (
            <span key={et.key}><span className="dot" style={{ background: et.color }} />{et.label} ({stats.overall.counts[et.key]})</span>
          ))}
        </div>
      </div>

      <div className="grid grid-2" style={{ marginTop: 16 }}>
        <div className="panel" style={{ marginTop: 0 }}>
          <div className="panel-head"><h2>By period</h2></div>
          <table className="data">
            <thead>
              <tr><th></th><th className="r">Scored</th><th className="r">Attempts</th><th className="r">Success</th>
                <th className="r">Median cycle</th><th className="r">Est. pts</th></tr>
            </thead>
            <tbody>
              {periodRows.map(({ label, s }) => (
                <tr key={label}>
                  <td>{label}</td>
                  <td className="r">{s.scored}</td>
                  <td className="r">{s.attempts}</td>
                  <td className="r">{fmtPct(s.success_rate)}</td>
                  <td className="r">{fmtSec(s.median_cycle_s)}</td>
                  <td className="r">{fmtNum(s.estimated_points)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {stats.overall.estimated_points == null && (
            <div className="small muted" style={{ marginTop: 8 }}>Points appear once point values are set in the season config.</div>
          )}
        </div>
        <div className="panel" style={{ marginTop: 0 }}>
          <div className="panel-head"><h2>Cycle times</h2><span className="small muted">time between scoring attempts</span></div>
          <CycleChart cycles={stats.cycles} />
        </div>
      </div>

      <div className="grid grid-2" style={{ marginTop: 16 }}>
        <div className="panel" style={{ marginTop: 0 }}>
          <div className="panel-head">
            <h2>Untagged stretches</h2>
            <span className="small muted">&gt; {season.inactivity_threshold_s}s with nothing tagged</span>
          </div>
          {stats.idle_gaps.length === 0 ? <div className="small muted">None.</div> : (
            <table className="data">
              <thead><tr><th>Period</th><th>From</th><th>To</th><th className="r">Length</th></tr></thead>
              <tbody>
                {stats.idle_gaps.map((g) => (
                  <tr key={`${g.start}-${g.end}`}>
                    <td>{periodLabel(g.period, season)}</td>
                    <td className="mono">{fmtTime(g.start)}</td>
                    <td className="mono">{fmtTime(g.end)}</td>
                    <td className="r">{fmtSec(g.duration)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="small muted" style={{ marginTop: 8 }}>
            These are gaps in tagging, not proof the robot was idle. Rewatch them before drawing conclusions.
          </div>
        </div>
        <div className="panel" style={{ marginTop: 0 }}>
          <div className="panel-head"><h2>All tags</h2></div>
          <table className="data">
            <thead><tr><th>Time</th><th>Action</th><th>Period</th><th>Source</th></tr></thead>
            <tbody>
              {[...actions].sort((a, b) => a.video_time - b.video_time).map((a) => {
                const t = offset != null ? a.video_time - offset : a.video_time
                return (
                  <tr key={a.id}>
                    <td className="mono">{fmtTime(t)}</td>
                    <td><span className="row" style={{ gap: 6 }}>
                      <span className="dot" style={{ background: types[a.event_type]?.color }} />
                      {types[a.event_type]?.label ?? a.event_type}</span></td>
                    <td className="muted">{offset != null ? periodLabel(periodAt(t, season), season) : '–'}</td>
                    <td><SourceBadge source={a.source} confirmed={a.confirmed} /></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {match.notes && (
        <div className="panel" style={{ marginTop: 16 }}>
          <div className="panel-head"><h2>Notes</h2></div>
          <div style={{ whiteSpace: 'pre-wrap' }}>{match.notes}</div>
        </div>
      )}
    </div>
  )
}
