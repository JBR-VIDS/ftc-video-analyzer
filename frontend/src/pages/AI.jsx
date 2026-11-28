import { useEffect, useState } from 'react'
import { api, uploadModel } from '../api.js'
import { ErrorBox, Loading, Tile } from '../components/common.jsx'

function Meter({ label, value, target }) {
  const pct = Math.min(100, (value / target) * 100)
  return (
    <div>
      <div className="row"><span>{label}</span><div className="spacer" /><strong className="num">{value} / {target}</strong></div>
      <div className="meter"><div style={{ width: `${pct}%` }} /></div>
    </div>
  )
}

const pct = (x) => `${Math.round(x * 100)}%`

export default function AI() {
  const [status, setStatus] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  const load = () => api.aiStatus().then(setStatus).catch(setError)
  useEffect(() => { load() }, [])

  async function onUpload(file) {
    if (!file) return
    setBusy(true)
    setError(null)
    try { await uploadModel(file); await load() } catch (e) { setError(e) } finally { setBusy(false) }
  }
  async function onRemove() {
    if (!window.confirm('Remove the installed model? Auto-detected tags already confirmed stay.')) return
    await api.removeModel().catch(setError)
    load()
  }

  if (!status) return error ? <ErrorBox error={error} /> : <Loading />
  const { meta, readiness: r } = status

  return (
    <div style={{ maxWidth: 980 }}>
      <div className="page-head">
        <div>
          <h1>AI score detection</h1>
          <div className="sub">A model that watches the goal and suggests score tags. A person confirms each one.</div>
        </div>
      </div>
      <ErrorBox error={error || status.error} />

      <div className="grid grid-2" style={{ marginTop: 12 }}>
        <div className="panel" style={{ marginTop: 0 }}>
          <div className="panel-head"><h2>Installed model</h2></div>
          {!status.installed ? (
            <div className="muted">None yet. Train one from your tagged matches (steps below), then install it here.</div>
          ) : (
            <div className="grid" style={{ gap: 12 }}>
              {meta.synthetic && (
                <div className="alert"><span className="alert-icon">!</span>
                  <div><strong>Trained on synthetic test videos.</strong> It proves the pipeline works and is useless on real
                    matches. Replace it with one trained on your footage.</div></div>
              )}
              <div className="tiles compact">
                <Tile label="Scores found" value={pct(meta.test.recall)} sub="recall, unseen matches" />
                <Tile label="Detections real" value={pct(meta.test.precision)} sub="precision" />
              </div>
              <div className="small muted">
                Trained {meta.trained_at} on {meta.train_matches} matches ({meta.train_scores} scores). Tested on
                {' '}{meta.test_matches} matches it never saw: {meta.test.true_positives} found, {meta.test.false_positives} false
                alarms, {meta.test.missed} missed. Confidence threshold {meta.threshold}.
              </div>
              {meta.test_per_match?.length > 0 && (
                <table className="data">
                  <thead><tr><th>Test match</th><th className="r">Real</th><th className="r">Found</th><th className="r">False alarms</th></tr></thead>
                  <tbody>{meta.test_per_match.map((m) => (
                    <tr key={m.match_id}><td>{m.match}</td><td className="r">{m.true_scores}</td>
                      <td className="r">{m.true_positives}</td><td className="r">{m.false_positives}</td></tr>
                  ))}</tbody>
                </table>
              )}
            </div>
          )}
          <div className="row" style={{ marginTop: 14 }}>
            <label className="btn" style={{ cursor: 'pointer' }}>
              {busy ? 'Installing…' : status.installed ? 'Replace model (.onnx)' : 'Install model (.onnx)'}
              <input type="file" accept=".onnx" hidden disabled={busy} onChange={(e) => onUpload(e.target.files[0])} />
            </label>
            {status.installed && <button className="btn btn-ghost" onClick={onRemove}>Remove</button>}
          </div>
        </div>

        <div className="panel" style={{ marginTop: 0 }}>
          <div className="panel-head"><h2>Training data so far</h2></div>
          <div className="grid" style={{ gap: 14 }}>
            <Meter label="Training-ready matches" value={r.ready_matches} target={r.target_matches} />
            <Meter label="Tagged scores in them" value={r.score_tags} target={r.target_scores} />
          </div>
          <div className="small muted" style={{ marginTop: 12 }}>
            A match counts when it has a video, the match start set, the goal marked, and the box
            <strong> "Every scoring attempt tagged"</strong> ticked. {r.matches_with_goal} match(es) have a goal marked.
            The targets are rough: below them, expect a weak model.
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><h2>How to train a model</h2></div>
        <ol className="steps-list">
          <li><strong>Film</strong> matches with the phone recorder: tripod, whole field, no zoom. Livestream recordings also work if
            the camera doesn't move.</li>
          <li><strong>Tag</strong> each match completely (every score <em>and</em> miss), mark the goal, and tick
            "Every scoring attempt tagged". Missed shots matter: they teach the model what a near-score that isn't one looks like.</li>
          <li><strong>Export and train</strong> on any computer with Python (a GPU or free Google Colab is faster):
            <pre className="cmd">{`pip install -r ml/requirements-ml.txt
python ml/export_dataset.py --data-dir "${status.model_path.replace(/[\\/]models[\\/]score_detector\.onnx$/, '')}"
python ml/train.py`}</pre>
            Training prints how the model did on matches it never saw. Believe that number, not your gut.</li>
          <li><strong>Install</strong> the file <span className="mono">ml/models/score_detector.onnx</span> with the button above, then use
            <strong> Auto-detect scores</strong> on a match and confirm or reject what it found.</li>
        </ol>
        <div className="small muted" style={{ marginTop: 14 }}>
          Auto-detected tags never count in stats until a person confirms them. Confirmed ones become training data for the
          next, better model.
        </div>
      </div>
    </div>
  )
}
