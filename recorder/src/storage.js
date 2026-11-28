// Everything the phone remembers between launches: pairing, last match details, and the
// queue of recordings waiting to upload. Videos themselves are files in the app's documents folder.
import AsyncStorage from '@react-native-async-storage/async-storage'
import { Directory, File, Paths } from 'expo-file-system'

const KEYS = { pairing: 'pairing', lastDetails: 'lastDetails', queue: 'queue' }

async function getJSON(key, fallback) {
  try {
    const raw = await AsyncStorage.getItem(key)
    return raw ? JSON.parse(raw) : fallback
  } catch {
    return fallback
  }
}
const setJSON = (key, value) => AsyncStorage.setItem(key, JSON.stringify(value))

export const loadPairing = () => getJSON(KEYS.pairing, null)
export const savePairing = (p) => setJSON(KEYS.pairing, p)
export const clearPairing = () => AsyncStorage.removeItem(KEYS.pairing)

export const loadLastDetails = () => getJSON(KEYS.lastDetails, null)
export const saveLastDetails = (d) => setJSON(KEYS.lastDetails, d)

export const loadQueue = () => getJSON(KEYS.queue, [])
export const saveQueue = (q) => setJSON(KEYS.queue, q)

// The camera writes to a cache folder Android may clear, so recordings are moved somewhere safe.
export async function keepRecording(tempUri, captureId) {
  const dir = new Directory(Paths.document, 'recordings')
  if (!dir.exists) dir.create({ intermediates: true })
  const src = new File(tempUri)
  const dest = new File(dir, `${captureId}.mp4`)
  await src.move(dest)
  return dest.uri
}

export function deleteRecordingFile(uri) {
  try {
    const f = new File(uri)
    if (f.exists) f.delete()
  } catch { /* already gone */ }
}

export function fileSize(uri) {
  try { return new File(uri).size ?? null } catch { return null }
}
