import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { api, uploadVideo } from '../api.js'
import {
  AllianceBadge, CaptureWarning, ErrorBox, Loading, SourceBadge, StatTiles, Warnings,
} from '../components/common.jsx'
import Timeline from '../components/Timeline.jsx'
import { eventTypeMap, fmtTime, periodAt, periodLabel } from '../util.js'

const FRAME = 1 / 30

export default function MatchWorkspace() {
  const { id } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const videoRef = useRef(null)

  const [match, setMatch] = useState(null)
  const [season, setSeason] = useState(null)
  const [actions, setActions] = useState([])
  const [stats, setStats] = useState(null)
  const [error, setError] = useState(null)
  const [selectedId, setSelectedId] = useState(null)
  const [videoTime, setVideoTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [rate, setRate] = useState(1)
  const [videoError, setVideoError] = useState(null)
  const [upload, setUpload] = useState({ progress: null, error: location.state?.uploadError ?? null })
  const [flash, setFlash] = useState(null)

  // ---------- data loading ----------
  const refresh = useCallback(async () => {
    const [a, s] = await Promise.all([api.actions(id), api.stats(id)])
    setActions(a)
    setStats(s)
  }, [id])

  useEffect(() => {
    let cancelled = false
    api.match(id)
      .then(async (m) => {
        const s = await api.season(m.season_key)
        if (cancelled) return
        setMatch(m)
        setSeason(s)
        await refresh()
      })
      .catch((e) => !cancelled && setError(e))
    return () => { cancelled = true }
  }, [id, refresh])

  // Smooth clock while playing (timeupdate only fires ~4x/second).
  useEffect(() => {
    if (!playing) return
    let raf
    const tick = () => {
      if (videoRef.current) setVideoTime(videoRef.current.currentTime)
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [playing])

  function showFlash(text) {
    setFlash(text)
    clearTimeout(showFlash.t)
    showFlash.t = setTimeout(() => setFlash(null), 1600)
  }

  // ---------- video controls ----------
  const seek = useCallback((t) => {
    const v = videoRef.current
    if (!v) return
    v.currentTime = Math.max(0, Math.min(t, v.duration || t))
    setVideoTime(v.currentTime)
  }, [])

  const togglePlay = useCallback(() => {
    const v = videoRef.current
    if (!v) return
    if (v.paused) v.play().catch(() => {})
    else v.pause()
  }, [])

  const step = useCallback((dt, pause = false) => {
    const v = videoRef.current
    if (!v) return
    if (pause) v.pause()
    seek(v.currentTime + dt)
  }, [seek])

  // ---------- mutations ----------
  const withErrors = (fn) => async (...args) => {
    try { await fn(...args) } catch (e) { setError(e) }
  }

  const addAction = useCallback(withErrors(async (eventType) => {
    const v = videoRef.current
    if (!v || !match?.has_video) return
    const created = await api.addAction(id, { event_type: eventType, video_time: v.currentTime })
    setSelectedId(created.id)
    const et = season.event_types.find((e) => e.key === eventType)
    const t = match.start_offset != null ? v.currentTime - match.start_offset : v.currentTime
    showFlash(`${et.label} at ${fmtTime(t)}`)
    await refresh()
  }), [id, match, season, refresh])

  const deleteAction = useCallback(withErrors(async (actionId) => {
    await api.deleteAction(actionId)
    setSelectedId(null)
    showFlash('Tag deleted')
    await refresh()
  }), [refresh])

  const updateAction = withErrors(async (actionId, data) => {
    await api.updateAction(actionId, data)
    await refresh()
  })

  const setStart = useCallback(withErrors(async (value) => {
    const m = await api.updateMatch(id, { start_offset: value })
    setMatch(m)
    showFlash(value == null ? 'Match start cleared' : `Match start set at video ${fmtTime(value)}`)
    await refresh()
  }), [id, refresh])

  async function handleUpload(file) {
    if (!file) return
    setUpload({ progress: 0, error: null })
    try {
      const m = await uploadVideo(id, file, (p) => setUpload({ progress: p, error: null }))
      setMatch(m)
      setVideoError(null)
      setUpload({ progress: null, error: null })
    } catch (e) {
      setUpload({ progress: null, error: e.message })
    }
  }

  async function deleteMatch() {
    if (!window.confirm('Delete this match, its video, and all its tags? This cannot be undone.')) return
    try {
      await api.deleteMatch(id)
      navigate('/')
    } catch (e) { setError(e) }
  }

  // ---------- keyboard shortcuts ----------
  // Keep the latest handlers in a ref so the listener never uses stale state.
  const keyState = useRef({})
  keyState.current = { season, actions, selectedId, addAction, deleteAction, togglePlay, step, setStart }

  useEffect(() => {
    function onKey(e) {
      const tag = e.target.tagName
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag) || e.metaKey || e.ctrlKey || e.altKey) return
      const s = keyState.current
      if (!s.season) return
      const key = e.key.toLowerCase()
      const handled = (() => {
        if (key === ' ' || key === 'k') return s.togglePlay(), true
        if (key === 'j') return s.step(-5), true
        if (key === 'l') return s.step(5), true
        if (e.key === 'ArrowLeft') return s.step(e.shiftKey ? -5 : -1), true
        if (e.key === 'ArrowRight') return s.step(e.shiftKey ? 5 : 1), true
        if (key === ',') return s.step(-FRAME, true), true
        if (key === '.') return s.step(FRAME, true), true
        if (key === 'o') return s.setStart(videoRef.current?.currentTime ?? 0), true
        if (e.key === 'Backspace' || e.key === 'Delete') {
          const target = s.selectedId ?? [...s.actions].sort((a, b) => b.id - a.id)[0]?.id
          if (target) s.deleteAction(target)
          return true
        }
        const et = s.season.event_types.find((t) => t.shortcut.toLowerCase() === key)
        if (et) return s.addAction(et.key), true
        return false
      })()
      if (handled) e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // ---------- render ----------
  if (error && !match) return <ErrorBox error={error} />
  if (!match || !season) return <Loading />

  const types = eventTypeMap(season)
  const offset = match.start_offset
  const matchTime = offset != null ? videoTime - offset : null
  const currentPeriod = matchTime != null ? periodAt(matchTime, season) : null
  const sorted = [...actions].sort((a, b) => a.video_time - b.video_time)
  const shownTime = (a) => (offset != null ? a.video_time - offset : a.video_time)

  return (
    <>
      <div className="page-head">
        <div>
          <div className="row">
            <h1>{match.team_number} · {match.match_label}</h1>
            <AllianceBadge alliance={match.alliance} />
          </div>
          <div className="sub">
            {match.competition_name || 'No competition'} · {season.name}
            {match.source === 'phone' ? ' · Recorded with the phone app' : match.video_original_name
              ? <> · <span className="mono small">{match.video_original_name}</span></> : null}
          </div>
        </div>
        <div className="row">
          <Link to={`/teams/${match.team_number}`} className="btn btn-ghost">Team trends</Link>
          <Link to={`/matches/${id}/report`} className="btn">Report</Link>
          <button className="btn btn-danger" onClick={deleteMatch}>Delete</button>
        </div>
      </div>

      <ErrorBox error={error} />
      {match.camera_moved && <div style={{ marginBottom: 12 }}><CaptureWarning match={match} /></div>}

      <div className="workspace">
        <div>
          {match.has_video ? (
            <div className="video-wrap">
              <video
                ref={videoRef}
                src={api.videoUrl(id)}
                preload="auto"
                onLoadedMetadata={(e) => { setDuration(e.target.duration); e.target.playbackRate = rate }}
                onPlay={() => setPlaying(true)}
                onPause={() => setPlaying(false)}
                onTimeUpdate={(e) => !playing && setVideoTime(e.target.currentTime)}
                onSeeked={(e) => setVideoTime(e.target.currentTime)}
                onError={() => setVideoError(true)}
                onClick={togglePlay}
              />
            </div>
          ) : (
            <div className="panel upload-box">
              <h2 style={{ marginBottom: 6 }}>Upload the match video</h2>
              <div className="small" style={{ marginBottom: 12 }}>MP4 (H.264) works in every browser.</div>
              <input type="file" accept="video/*,.mp4,.mov,.webm,.m4v,.mkv"
                onChange={(e) => handleUpload(e.target.files[0])} disabled={upload.progress != null} />
              {upload.progress != null && (
                <div className="progress"><div style={{ width: `${upload.progress * 100}%` }} /></div>
              )}
            </div>
          )}
          {upload.error && <div style={{ marginTop: 10 }}><ErrorBox error={upload.error} /></div>}
          {videoError && (
            <div className="alert error" style={{ marginTop: 10 }}>
              <span className="alert-icon">✕</span>
              <div>
                This browser can't play this video's format (common with iPhone HEVC .mov files).
                Convert it to MP4 and upload again:
                <div className="mono small" style={{ marginTop: 6 }}>
                  ffmpeg -i input.mov -c:v libx264 -preset veryfast -crf 23 -c:a aac output.mp4
                </div>
              </div>
            </div>
          )}

          {match.has_video && (
            <>
              <div className="transport">
                <button className="btn" onClick={togglePlay} aria-label={playing ? 'Pause' : 'Play'}>
                  {playing ? '❚❚ Pause' : '▶ Play'}
                </button>
                <div className="clock">
                  {matchTime != null ? (
                    <>
                      <strong>{fmtTime(matchTime)}</strong>{' '}
                      <span className="period-chip">{periodLabel(currentPeriod, season)}</span>{' '}
                      <span>video {fmtTime(videoTime)}</span>
                    </>
                  ) : (
                    <><strong>{fmtTime(videoTime)}</strong> video time</>
                  )}
                </div>
                <div className="spacer" />
                <select className="compact" value={rate} aria-label="Playback speed"
                  onChange={(e) => { const r = Number(e.target.value); setRate(r); if (videoRef.current) videoRef.current.playbackRate = r }}>
                  {[0.25, 0.5, 1, 1.5, 2].map((r) => <option key={r} value={r}>{r}×</option>)}
                </select>
                <button className="btn" onClick={() => setStart(videoRef.current?.currentTime ?? 0)}
                  title="Pause on the frame where autonomous begins, then click (shortcut O)">
                  Set match start here <span className="kbd">O</span>
                </button>
                {offset != null && (
                  <button className="btn btn-ghost btn-sm" onClick={() => setStart(null)}>Clear start</button>
                )}
              </div>

              <Timeline season={season} actions={actions} offset={offset} duration={duration}
                currentTime={videoTime} selectedId={selectedId}
                onSeek={seek} onSelect={setSelectedId} />

              <div className="tag-pad">
                {season.event_types.map((et) => (
                  <button key={et.key} className="tag-btn" onClick={() => addAction(et.key)}>
                    <span className="dot" style={{ background: et.color }} />
                    {et.label}
                    <span className="kbd">{et.shortcut.toUpperCase()}</span>
                  </button>
                ))}
              </div>
              <div className="small muted" style={{ marginTop: 10, minHeight: 20 }}>
                {flash ? <span style={{ color: 'var(--text-primary)' }}>✓ {flash}</span> : (
                  <>
                    <span className="kbd">Space</span> play/pause · <span className="kbd">←</span><span className="kbd">→</span> 1s
                    (Shift 5s) · <span className="kbd">,</span><span className="kbd">.</span> one frame ·{' '}
                    <span className="kbd">⌫</span> delete selected/last tag
                  </>
                )}
              </div>
            </>
          )}
        </div>

        <div>
          <div className="panel">
            <div className="panel-head"><h2>Live stats</h2></div>
            <StatTiles stats={stats} compact />
            {stats?.warnings.length > 0 && <div style={{ marginTop: 12 }}><Warnings items={stats.warnings} /></div>}
          </div>

          <div className="panel">
            <div className="panel-head">
              <h2>Tags <span className="muted num">({actions.length})</span></h2>
              <a className="btn btn-sm btn-ghost" href={api.csvUrl(id)}>CSV</a>
            </div>
            {sorted.length === 0 ? (
              <div className="small muted">
                {match.has_video ? 'Play the video and press a shortcut key to tag an action.' : 'Upload a video to start tagging.'}
              </div>
            ) : (
              <div className="action-list">
                {sorted.map((a) => {
                  const et = types[a.event_type]
                  const t = shownTime(a)
                  const selected = a.id === selectedId
                  return (
                    <div key={a.id} className={`action-row${selected ? ' selected' : ''}`}
                      onClick={() => { setSelectedId(a.id); seek(a.video_time) }}>
                      <span className="dot" style={{ background: et?.color ?? '#888' }} />
                      <span className="time">{fmtTime(t)}</span>
                      <span>
                        {selected ? (
                          <select className="compact" value={a.event_type} onClick={(e) => e.stopPropagation()}
                            onChange={(e) => updateAction(a.id, { event_type: e.target.value })}
                            aria-label="Change action type">
                            {season.event_types.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
                          </select>
                        ) : (et?.label ?? a.event_type)}
                        {selected && (
                          <button className="btn btn-ghost btn-sm" title="Move this tag to the current video time"
                            onClick={(e) => { e.stopPropagation(); updateAction(a.id, { video_time: videoRef.current?.currentTime ?? a.video_time }) }}>
                            Move to playhead
                          </button>
                        )}
                        {offset != null && <div className="period">{periodLabel(periodAt(t, season), season)}</div>}
                      </span>
                      <SourceBadge source={a.source} confirmed={a.confirmed} />
                      <span className="row" style={{ gap: 2 }}>
                        <button className="btn btn-ghost btn-sm" aria-label="Delete tag"
                          onClick={(e) => { e.stopPropagation(); deleteAction(a.id) }}>✕</button>
                      </span>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  )
}
