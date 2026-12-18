// All calls to the FastAPI backend go through here.

async function request(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const data = await res.json()
      detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
    } catch { /* not JSON */ }
    throw new Error(detail || `Request failed (${res.status})`)
  }
  return res.status === 204 ? null : res.json()
}

export const api = {
  seasons: () => request('GET', '/api/seasons'),
  season: (key) => request('GET', `/api/seasons/${key}`),

  matches: (teamNumber) =>
    request('GET', teamNumber ? `/api/matches?team_number=${teamNumber}` : '/api/matches'),
  match: (id) => request('GET', `/api/matches/${id}`),
  createMatch: (data) => request('POST', '/api/matches', data),
  updateMatch: (id, data) => request('PATCH', `/api/matches/${id}`, data),
  deleteMatch: (id) => request('DELETE', `/api/matches/${id}`),

  actions: (matchId) => request('GET', `/api/matches/${matchId}/actions`),
  addAction: (matchId, data) => request('POST', `/api/matches/${matchId}/actions`, data),
  updateAction: (id, data) => request('PATCH', `/api/actions/${id}`, data),
  deleteAction: (id) => request('DELETE', `/api/actions/${id}`),

  stats: (matchId) => request('GET', `/api/matches/${matchId}/stats`),
  teams: () => request('GET', '/api/teams'),
  teamSummary: (number) => request('GET', `/api/teams/${number}/summary`),

  aiStatus: () => request('GET', '/api/ai/status'),
  removeModel: () => request('DELETE', '/api/ai/model'),
  detect: (matchId) => request('POST', `/api/matches/${matchId}/detect`),
  readScoreboard: (matchId) => request('POST', `/api/matches/${matchId}/read-scoreboard`),
  confirmAllAuto: (matchId) => request('POST', `/api/matches/${matchId}/auto/confirm-all`),
  rejectPendingAuto: (matchId) => request('DELETE', `/api/matches/${matchId}/auto/pending`),

  analysis: (matchId) => request('GET', `/api/matches/${matchId}/analysis`),
  analyze: (matchId) => request('POST', `/api/matches/${matchId}/analyze`),

  settings: () => request('GET', '/api/settings'),
  saveSettings: (data) => request('PUT', '/api/settings', data),
  overview: (team) => request('GET', team ? `/api/season/overview?team=${team}` : '/api/season/overview'),
  live: (matchId) => request('GET', `/api/matches/${matchId}/live`),
  recoil: () => request('GET', '/api/recoil'),
  recoilCsvUrl: () => '/api/recoil.csv',
  queue: () => request('GET', '/api/analysis/queue'),
  rerunAll: () => request('POST', '/api/analysis/rerun-all'),
  inboxUpload: async (files) => {
    const form = new FormData()
    for (const f of files) form.append('files', f)
    const res = await fetch('/api/inbox/upload', { method: 'POST', body: form })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Upload failed')
    return data
  },

  pairing: () => request('GET', '/api/phone/pairing'),
  resetPairing: () => request('POST', '/api/phone/pairing/reset'),

  videoUrl: (matchId) => `/api/matches/${matchId}/video`,
  csvUrl: (matchId) => `/api/matches/${matchId}/export.csv`,
  jsonUrl: (matchId) => `/api/matches/${matchId}/export.json`,
  allJsonUrl: () => '/api/export/all.json',
}

// fetch() can't report upload progress, so uploads use XMLHttpRequest.
export function uploadVideo(matchId, file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `/api/matches/${matchId}/video`)
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total)
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText))
      else {
        let msg = `Upload failed (${xhr.status})`
        try { msg = JSON.parse(xhr.responseText).detail || msg } catch { /* ignore */ }
        reject(new Error(msg))
      }
    }
    xhr.onerror = () => reject(new Error('Upload failed: network error'))
    const form = new FormData()
    form.append('file', file)
    xhr.send(form)
  })
}

export async function uploadModel(file) {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch('/api/ai/model', { method: 'POST', body: form })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || `Upload failed (${res.status})`)
  return data
}
