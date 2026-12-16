import { useEffect, useRef, useState } from 'react'
import { Alert, BackHandler, Pressable, StyleSheet, Text, View } from 'react-native'
import { CameraView, useCameraPermissions, useMicrophonePermissions } from 'expo-camera'
import { randomUUID } from 'expo-crypto'
import { useKeepAwake } from 'expo-keep-awake'
import * as ScreenOrientation from 'expo-screen-orientation'
import { Gyroscope } from 'expo-sensors'
import { keepRecording } from '../storage'
import { colors } from '../theme'
import { Button, Muted } from '../ui'

const GYRO_INTERVAL_MS = 100
const MOVING_RAD_PER_S = 0.15 // about 9 degrees per second of rotation
const IGNORE_FIRST_S = 2 // pressing Record shakes the phone a little
const MOVED_FLAG_S = 1 // more than this much movement marks the video as "moved"
const MAX_MINUTES = 10
// A match is ~2:38. Stopping by itself means nobody has to be back at the phone right at the buzzer;
// the laptop finds the real start and end from the field sounds.
const AUTO_STOP_S = 4 * 60

const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`

export default function RecordScreen({ details, onSaved, onCancel }) {
  useKeepAwake() // the screen must not sleep mid-match
  const [camPerm, requestCam] = useCameraPermissions()
  const [micPerm, requestMic] = useMicrophonePermissions()
  const camRef = useRef(null)
  const [ready, setReady] = useState(false)
  const [recording, setRecording] = useState(false)
  const [saving, setSaving] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [moving, setMoving] = useState(false)
  const [movedSeconds, setMovedSeconds] = useState(0)
  const [gyroAvailable, setGyroAvailable] = useState(true)

  const rec = useRef({ active: false, startedAt: 0, moved: 0, captureId: null, recordedAt: null })
  const movingRef = useRef(false)

  // Landscape only while filming.
  useEffect(() => {
    ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock.LANDSCAPE).catch(() => {})
    return () => { ScreenOrientation.unlockAsync().catch(() => {}) }
  }, [])

  // Don't let the back button kill a recording.
  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      if (rec.current.active) return true
      onCancel()
      return true
    })
    return () => sub.remove()
  }, [onCancel])

  // Movement detection from the gyroscope.
  useEffect(() => {
    let sub
    Gyroscope.isAvailableAsync().then((ok) => {
      setGyroAvailable(ok)
      if (!ok) return
      Gyroscope.setUpdateInterval(GYRO_INTERVAL_MS)
      sub = Gyroscope.addListener(({ x, y, z }) => {
        const isMoving = Math.hypot(x, y, z) > MOVING_RAD_PER_S
        if (isMoving !== movingRef.current) {
          movingRef.current = isMoving
          setMoving(isMoving)
        }
        const r = rec.current
        if (r.active && isMoving && (Date.now() - r.startedAt) / 1000 > IGNORE_FIRST_S) {
          r.moved += GYRO_INTERVAL_MS / 1000
          setMovedSeconds(r.moved)
        }
      })
    })
    return () => sub?.remove()
  }, [])

  // Recording timer.
  useEffect(() => {
    if (!recording) return
    const t = setInterval(() => setElapsed((Date.now() - rec.current.startedAt) / 1000), 250)
    return () => clearInterval(t)
  }, [recording])

  useEffect(() => {
    if (recording && elapsed >= AUTO_STOP_S && rec.current.active) stop()
  }, [recording, elapsed])

  async function start() {
    if (!camRef.current || !ready) return
    const r = rec.current
    Object.assign(r, { active: true, startedAt: Date.now(), moved: 0, captureId: randomUUID(), recordedAt: new Date().toISOString() })
    setMovedSeconds(0)
    setElapsed(0)
    setRecording(true)
    try {
      // Resolves when stopRecording() is called (or the time limit is reached).
      const result = await camRef.current.recordAsync({ maxDuration: MAX_MINUTES * 60 })
      r.active = false
      setRecording(false)
      if (!result?.uri) throw new Error('The camera did not return a video file.')
      setSaving(true)
      const uri = await keepRecording(result.uri, r.captureId)
      onSaved({
        ...details,
        captureId: r.captureId,
        uri,
        recordedAt: r.recordedAt,
        durationS: Math.round((Date.now() - r.startedAt) / 1000),
        movedSeconds: r.moved,
        cameraMoved: r.moved > MOVED_FLAG_S,
        gyroAvailable,
      })
    } catch (e) {
      r.active = false
      setRecording(false)
      setSaving(false)
      Alert.alert('Recording failed', String(e?.message || e))
    }
  }

  function stop() {
    rec.current.active = false // stop counting movement before the finger hits the screen
    camRef.current?.stopRecording()
  }

  if (!camPerm || !micPerm) return <View style={styles.black} />
  if (!camPerm.granted || !micPerm.granted) {
    return (
      <View style={[styles.black, styles.center]}>
        <Muted style={{ textAlign: 'center', marginBottom: 14, maxWidth: 420 }}>
          The recorder needs the camera, and the microphone so the laptop can find match start and end from the field sounds.
        </Muted>
        <Button title="Allow camera and microphone" kind="primary"
          onPress={async () => { await requestCam(); await requestMic() }} />
        <Button title="Back" onPress={onCancel} style={{ marginTop: 10 }} />
      </View>
    )
  }

  const flagged = movedSeconds > MOVED_FLAG_S
  return (
    <View style={styles.black}>
      <CameraView
        ref={camRef}
        style={StyleSheet.absoluteFill}
        facing="back"
        mode="video"
        zoom={0}
        videoQuality="1080p"
        onCameraReady={() => setReady(true)}
        onMountError={(e) => Alert.alert('Camera error', e?.message ?? 'Could not start the camera')}
      />

      {/* Framing guide: get all four field corners inside these brackets. */}
      <View pointerEvents="none" style={styles.guide}>
        <View style={[styles.corner, { top: 0, left: 0, borderTopWidth: 3, borderLeftWidth: 3 }]} />
        <View style={[styles.corner, { top: 0, right: 0, borderTopWidth: 3, borderRightWidth: 3 }]} />
        <View style={[styles.corner, { bottom: 0, left: 0, borderBottomWidth: 3, borderLeftWidth: 3 }]} />
        <View style={[styles.corner, { bottom: 0, right: 0, borderBottomWidth: 3, borderRightWidth: 3 }]} />
      </View>

      <View style={styles.topBar} pointerEvents="box-none">
        <Text style={styles.pill}>
          {details.teamNumber} · {details.matchLabel} · {details.alliance === 'red' ? 'Red' : 'Blue'}
        </Text>
        {gyroAvailable && (
          <Text style={[styles.pill, { color: moving ? colors.warning : colors.good }]}>
            {moving ? '● Phone moving' : '● Steady'}
          </Text>
        )}
        {recording && flagged && (
          <Text style={[styles.pill, { color: colors.critical }]}>Moved {movedSeconds.toFixed(0)}s: keep it still</Text>
        )}
      </View>

      {!recording && !saving && (
        <Text style={styles.hint} pointerEvents="none">
          Tripod · whole field inside the corners · don't zoom · start before the match · stops by itself at 4:00
        </Text>
      )}

      <View style={styles.side}>
        {recording && <Text style={styles.timer}>● {fmt(elapsed)} / {fmt(AUTO_STOP_S)}</Text>}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={recording ? 'Stop recording' : 'Start recording'}
          disabled={!ready || saving}
          onPress={recording ? stop : start}
          style={({ pressed }) => [styles.recOuter, (!ready || saving) && { opacity: 0.4 }, pressed && { opacity: 0.7 }]}>
          <View style={recording ? styles.recStop : styles.recDot} />
        </Pressable>
        {saving ? <Text style={styles.sideText}>Saving…</Text>
          : !recording && <Pressable onPress={onCancel}><Text style={styles.sideText}>Cancel</Text></Pressable>}
      </View>
    </View>
  )
}

const styles = StyleSheet.create({
  black: { flex: 1, backgroundColor: '#000' },
  center: { alignItems: 'center', justifyContent: 'center', padding: 24 },
  guide: { position: 'absolute', top: '12%', bottom: '10%', left: '6%', right: '16%' },
  corner: { position: 'absolute', width: 34, height: 34, borderColor: 'rgba(255,255,255,0.85)' },
  topBar: { position: 'absolute', top: 12, left: 16, right: 120, flexDirection: 'row', gap: 8, flexWrap: 'wrap' },
  pill: { color: colors.text, backgroundColor: 'rgba(0,0,0,0.6)', paddingHorizontal: 10, paddingVertical: 5,
    borderRadius: 999, fontSize: 13, fontWeight: '600', overflow: 'hidden' },
  hint: { position: 'absolute', bottom: 14, left: 16, right: 120, color: colors.text, fontSize: 13,
    backgroundColor: 'rgba(0,0,0,0.55)', padding: 8, borderRadius: 8, textAlign: 'center', overflow: 'hidden' },
  side: { position: 'absolute', right: 0, top: 0, bottom: 0, width: 110, alignItems: 'center', justifyContent: 'center',
    gap: 14, backgroundColor: 'rgba(0,0,0,0.35)' },
  timer: { color: colors.critical, fontSize: 16, fontWeight: '700', fontVariant: ['tabular-nums'] },
  recOuter: { width: 74, height: 74, borderRadius: 37, borderWidth: 4, borderColor: '#fff', alignItems: 'center', justifyContent: 'center' },
  recDot: { width: 56, height: 56, borderRadius: 28, backgroundColor: colors.critical },
  recStop: { width: 30, height: 30, borderRadius: 6, backgroundColor: colors.critical },
  sideText: { color: colors.text, fontSize: 14 },
})
