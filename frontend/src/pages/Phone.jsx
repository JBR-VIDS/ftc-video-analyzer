import { useEffect, useRef, useState } from 'react'
import QRCode from 'qrcode'
import { api } from '../api.js'
import { ErrorBox, Loading } from '../components/common.jsx'

export default function Phone() {
  const [info, setInfo] = useState(null)
  const [urlIndex, setUrlIndex] = useState(0)
  const [error, setError] = useState(null)
  const canvasRef = useRef(null)

  const load = () => api.pairing().then(setInfo).catch(setError)
  useEffect(() => { load() }, [])

  const url = info?.urls[urlIndex]
  useEffect(() => {
    if (!url || !canvasRef.current) return
    // The QR holds the laptop's address and the pairing code. The phone app scans it once.
    const payload = JSON.stringify({ app: 'ftc-video-analyzer', url, token: info.token })
    QRCode.toCanvas(canvasRef.current, payload, { width: 260, margin: 2, errorCorrectionLevel: 'M' })
  }, [url, info])

  async function reset() {
    if (!window.confirm('Make a new pairing code? Phones paired with the old code will need to scan again.')) return
    await api.resetPairing().catch(setError)
    load()
  }

  if (error) return <ErrorBox error={error} />
  if (!info) return <Loading />

  return (
    <div style={{ maxWidth: 860 }}>
      <div className="page-head">
        <div>
          <h1>Phone recorder</h1>
          <div className="sub">Pair the Android recorder app with this laptop so recorded matches upload here automatically.</div>
        </div>
      </div>

      <div className="grid grid-2">
        <div className="panel" style={{ marginTop: 0, textAlign: 'center' }}>
          {info.urls.length === 0 ? (
            <div className="alert error" style={{ textAlign: 'left' }}>
              <span className="alert-icon">✕</span>
              <div>This laptop isn't connected to a network. Join the same Wi-Fi or hotspot as the phone, then refresh.</div>
            </div>
          ) : (
            <>
              <canvas ref={canvasRef} style={{ borderRadius: 8, background: '#fff' }} aria-label="Pairing QR code" />
              <div className="mono" style={{ marginTop: 10 }}>{url}</div>
              {info.urls.length > 1 && (
                <div style={{ marginTop: 8 }}>
                  <select className="compact" value={urlIndex} onChange={(e) => setUrlIndex(Number(e.target.value))}
                    aria-label="Network address">
                    {info.urls.map((u, i) => <option key={u} value={i}>{u}</option>)}
                  </select>
                  <div className="small muted" style={{ marginTop: 4 }}>Several networks found. Pick the one the phone is on.</div>
                </div>
              )}
            </>
          )}
          <div className="small muted" style={{ marginTop: 12 }}>
            Pairing code <span className="mono" style={{ color: 'var(--text-primary)' }}>{info.token}</span>
          </div>
          <div className="row" style={{ justifyContent: 'center', marginTop: 10 }}>
            <button className="btn btn-sm" onClick={load}>Refresh</button>
            <button className="btn btn-sm btn-ghost" onClick={reset}>New code</button>
          </div>
        </div>

        <div className="panel" style={{ marginTop: 0 }}>
          <h2 style={{ marginBottom: 10 }}>Connect</h2>
          <ol style={{ margin: 0, paddingLeft: 18, display: 'grid', gap: 8 }}>
            <li>Put the phone and this laptop on the <strong>same network</strong>. Venue Wi-Fi often blocks devices from
              talking to each other, so the reliable option is to turn on the phone's hotspot and connect the laptop to it.</li>
            <li>Open the recorder app, tap <strong>Pair with laptop</strong>, and scan this code.</li>
            <li>If Windows asks whether to allow network access, choose <strong>Private networks</strong>.</li>
          </ol>
          <h2 style={{ margin: '18px 0 10px' }}>Filming rules</h2>
          <ul style={{ margin: 0, paddingLeft: 18, display: 'grid', gap: 6 }} className="muted">
            <li>Tripod, as high as possible, landscape</li>
            <li>The whole field in frame, all four corners visible</li>
            <li>Start recording before the match, stop after it ends</li>
            <li>Don't touch, zoom, or move the phone while recording</li>
          </ul>
          <div className="small muted" style={{ marginTop: 14 }}>
            Only the recorder app can connect from the network, and only with this code. Your dashboard and data stay
            private to this laptop.
          </div>
        </div>
      </div>
    </div>
  )
}
