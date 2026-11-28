import { useEffect, useRef, useState } from 'react'

/**
 * Draws the goal boxes over the video, and lets you drag a new one when `drawing` is on.
 * Boxes are stored as fractions (0..1) of the video's own picture, so they stay right at any
 * window size, and the letterbox bars around a video don't count.
 */
export default function GoalOverlay({ videoRef, rois, drawing, onAdd }) {
  const layerRef = useRef(null)
  const [rect, setRect] = useState(null) // where the video picture sits inside the layer
  const [drag, setDrag] = useState(null)

  useEffect(() => {
    const layer = layerRef.current
    const video = videoRef.current
    if (!layer || !video) return
    const measure = () => {
      const W = layer.clientWidth, H = layer.clientHeight
      const vw = video.videoWidth, vh = video.videoHeight
      if (!vw || !vh) return
      const scale = Math.min(W / vw, H / vh)
      const w = vw * scale, h = vh * scale
      setRect({ left: (W - w) / 2, top: (H - h) / 2, width: w, height: h })
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(layer)
    video.addEventListener('loadedmetadata', measure)
    return () => { ro.disconnect(); video.removeEventListener('loadedmetadata', measure) }
  }, [videoRef])

  const toFrac = (e) => {
    const b = layerRef.current.getBoundingClientRect()
    const x = (e.clientX - b.left - rect.left) / rect.width
    const y = (e.clientY - b.top - rect.top) / rect.height
    return { x: Math.min(1, Math.max(0, x)), y: Math.min(1, Math.max(0, y)) }
  }

  function down(e) {
    if (!drawing || !rect) return
    e.preventDefault()
    const p = toFrac(e)
    setDrag({ x0: p.x, y0: p.y, x1: p.x, y1: p.y })
  }
  function move(e) {
    if (!drag) return
    const p = toFrac(e)
    setDrag({ ...drag, x1: p.x, y1: p.y })
  }
  function up() {
    if (!drag) return
    const box = norm(drag)
    setDrag(null)
    if (box.w > 0.015 && box.h > 0.015) onAdd(box)
  }

  const norm = (d) => ({ x: Math.min(d.x0, d.x1), y: Math.min(d.y0, d.y1), w: Math.abs(d.x1 - d.x0), h: Math.abs(d.y1 - d.y0) })
  const style = (b) => rect && ({
    left: rect.left + b.x * rect.width, top: rect.top + b.y * rect.height,
    width: b.w * rect.width, height: b.h * rect.height,
  })

  return (
    <div ref={layerRef} className={`goal-layer${drawing ? ' drawing' : ''}`}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerLeave={up}>
      {rect && rois.map((b, i) => (
        <div key={i} className="goal-box" style={style(b)}><span>Goal {rois.length > 1 ? i + 1 : ''}</span></div>
      ))}
      {rect && drag && <div className="goal-box draft" style={style(norm(drag))} />}
      {drawing && <div className="goal-hint">Drag a box around the goal opening</div>}
    </div>
  )
}
