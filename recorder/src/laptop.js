// Talking to the laptop app over the local network.
import { File, UploadType } from 'expo-file-system'

// The laptop shows a QR code containing {"app":"ftc-video-analyzer","url":"http://...:8765","token":"..."}.
export function parsePairingQR(data) {
  try {
    const p = JSON.parse(data)
    if (p.app !== 'ftc-video-analyzer' || !/^https?:\/\//.test(p.url) || !p.token) return null
    return { url: p.url.replace(/\/+$/, ''), token: String(p.token) }
  } catch {
    return null
  }
}

export async function ping(pairing, timeoutMs = 3000) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const res = await fetch(`${pairing.url}/api/phone/ping`, {
      headers: { 'X-Pair-Token': pairing.token },
      signal: controller.signal,
    })
    if (res.status === 401) return { ok: false, reason: 'Pairing code was changed on the laptop. Scan again.' }
    if (!res.ok) return { ok: false, reason: `Laptop answered with error ${res.status}` }
    return { ok: true }
  } catch {
    return { ok: false, reason: 'Laptop not reachable. Same network? Is the app open?' }
  } finally {
    clearTimeout(timer)
  }
}

/** Upload one recording. Safe to retry: the laptop ignores duplicates with the same captureId. */
export async function uploadRecording(pairing, rec, onProgress) {
  const file = new File(rec.uri)
  if (!file.exists) throw new Error('Video file is missing from the phone')
  const parameters = {
    capture_id: rec.captureId,
    team_number: String(rec.teamNumber),
    match_label: rec.matchLabel,
    alliance: rec.alliance,
    recorded_at: rec.recordedAt,
    camera_moved: String(rec.cameraMoved),
    moved_seconds: String(Math.round(rec.movedSeconds * 10) / 10),
  }
  if (rec.competition) parameters.competition_name = rec.competition

  const task = file.createUploadTask(`${pairing.url}/api/phone/upload`, {
    uploadType: UploadType.MULTIPART,
    fieldName: 'file',
    mimeType: 'video/mp4',
    headers: { 'X-Pair-Token': pairing.token },
    parameters,
    onProgress: ({ bytesSent, totalBytes }) => totalBytes && onProgress?.(bytesSent / totalBytes),
  })
  try {
    const result = await task.uploadAsync()
    if (result.status === 200 || result.status === 201) return JSON.parse(result.body)
    let detail = `error ${result.status}`
    try { detail = JSON.parse(result.body).detail || detail } catch { /* not JSON */ }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  } finally {
    task.release()
  }
}
