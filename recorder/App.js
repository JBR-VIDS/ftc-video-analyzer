import { useCallback, useEffect, useRef, useState } from 'react'
import { AppState } from 'react-native'
import { StatusBar } from 'expo-status-bar'
import { SafeAreaProvider } from 'react-native-safe-area-context'
import { ping, uploadRecording } from './src/laptop'
import {
  clearPairing, deleteRecordingFile, fileSize, loadLastDetails, loadPairing, loadQueue,
  saveLastDetails, savePairing, saveQueue,
} from './src/storage'
import DetailsScreen from './src/screens/DetailsScreen'
import HomeScreen from './src/screens/HomeScreen'
import PairScreen from './src/screens/PairScreen'
import RecordScreen from './src/screens/RecordScreen'

export default function App() {
  const [screen, setScreen] = useState('home') // home | pair | details | record
  const [pairing, setPairing] = useState(null)
  const [connection, setConnection] = useState(null)
  const [queue, setQueue] = useState([])
  const [lastDetails, setLastDetails] = useState(null)
  const [details, setDetails] = useState(null)
  const [uploading, setUploading] = useState(false)
  const queueRef = useRef([])
  const loaded = useRef(false)

  // ---------- persistence ----------
  useEffect(() => {
    (async () => {
      const [p, q, d] = await Promise.all([loadPairing(), loadQueue(), loadLastDetails()])
      // An upload that was in progress when the app closed didn't finish.
      const fixed = q.map((r) => (r.status === 'uploading' ? { ...r, status: 'pending', progress: 0 } : r))
      queueRef.current = fixed
      setQueue(fixed)
      setPairing(p)
      setLastDetails(d)
      loaded.current = true
    })()
  }, [])

  const updateQueue = useCallback((fn) => {
    const next = fn(queueRef.current)
    queueRef.current = next
    setQueue(next)
    // Progress ticks are frequent; only persist meaningful changes.
    saveQueue(next.map(({ progress, ...rest }) => rest))
  }, [])

  const patch = (captureId, changes) =>
    updateQueue((q) => q.map((r) => (r.captureId === captureId ? { ...r, ...changes } : r)))

  // ---------- connection checks ----------
  const check = useCallback(async (p = pairing) => {
    if (!p) return null
    setConnection(null)
    const result = await ping(p)
    setConnection(result)
    return result
  }, [pairing])

  useEffect(() => {
    if (!pairing || screen !== 'home') return
    check()
    const t = setInterval(check, 15000)
    const sub = AppState.addEventListener('change', (s) => s === 'active' && check())
    return () => { clearInterval(t); sub.remove() }
  }, [pairing, screen, check])

  // ---------- uploads (one at a time) ----------
  const uploadIds = useCallback(async (ids) => {
    if (!pairing || uploading) return
    setUploading(true)
    try {
      for (const id of ids) {
        const rec = queueRef.current.find((r) => r.captureId === id)
        if (!rec || rec.status === 'uploaded') continue
        patch(id, { status: 'uploading', progress: 0, error: null })
        try {
          const match = await uploadRecording(pairing, rec, (p) => patch(id, { progress: p }))
          patch(id, { status: 'uploaded', progress: 1, matchId: match.id })
        } catch (e) {
          patch(id, { status: 'failed', error: String(e?.message || e) })
          const c = await check()
          if (!c?.ok) break // laptop gone; don't burn through the rest of the queue
        }
      }
    } finally {
      setUploading(false)
    }
  }, [pairing, uploading, check])

  // When the laptop becomes reachable, send anything waiting.
  useEffect(() => {
    if (connection?.ok && !uploading) {
      const waiting = queueRef.current.filter((r) => r.status === 'pending').map((r) => r.captureId)
      if (waiting.length) uploadIds(waiting)
    }
  }, [connection, queue.length]) // eslint-disable-line react-hooks/exhaustive-deps

  // ---------- actions ----------
  function onSaved(rec) {
    const item = { ...rec, sizeBytes: fileSize(rec.uri), status: 'pending', progress: 0, error: null }
    updateQueue((q) => [item, ...q])
    const d = { teamNumber: rec.teamNumber, matchLabel: rec.matchLabel, alliance: rec.alliance, competition: rec.competition }
    setLastDetails(d)
    saveLastDetails(d)
    setScreen('home')
    check() // triggers the auto-upload effect if the laptop is there
  }

  function onDelete(captureId) {
    const rec = queueRef.current.find((r) => r.captureId === captureId)
    if (rec) deleteRecordingFile(rec.uri)
    updateQueue((q) => q.filter((r) => r.captureId !== captureId))
  }

  function onClearUploaded() {
    queueRef.current.filter((r) => r.status === 'uploaded').forEach((r) => deleteRecordingFile(r.uri))
    updateQueue((q) => q.filter((r) => r.status !== 'uploaded'))
  }

  let content
  if (screen === 'pair') {
    content = (
      <PairScreen
        onCancel={() => setScreen('home')}
        onPaired={(p) => { setPairing(p); savePairing(p); setConnection({ ok: true }); setScreen('home') }}
      />
    )
  } else if (screen === 'details') {
    content = (
      <DetailsScreen last={lastDetails} onCancel={() => setScreen('home')}
        onStart={(d) => { setDetails(d); setScreen('record') }} />
    )
  } else if (screen === 'record') {
    content = <RecordScreen details={details} onSaved={onSaved} onCancel={() => setScreen('home')} />
  } else {
    content = (
      <HomeScreen
        pairing={pairing} connection={connection} queue={queue} uploading={uploading}
        onPair={() => setScreen('pair')}
        onUnpair={() => { setPairing(null); clearPairing(); setConnection(null) }}
        onCheck={() => check()}
        onRecord={() => setScreen('details')}
        onUpload={(id) => uploadIds([id])}
        onUploadAll={() => uploadIds(queueRef.current.filter((r) => r.status !== 'uploaded').map((r) => r.captureId))}
        onDelete={onDelete}
        onClearUploaded={onClearUploaded}
      />
    )
  }

  return (
    <SafeAreaProvider>
      <StatusBar style="light" hidden={screen === 'record'} />
      {content}
    </SafeAreaProvider>
  )
}
