import { useRef, useState } from 'react'
import { StyleSheet, Text, TextInput, View } from 'react-native'
import { CameraView, useCameraPermissions } from 'expo-camera'
import { SafeAreaView } from 'react-native-safe-area-context'
import { parsePairingQR, ping } from '../laptop'
import { colors } from '../theme'
import { Button, Card, Label, Muted } from '../ui'

export default function PairScreen({ onPaired, onCancel }) {
  const [permission, requestPermission] = useCameraPermissions()
  const [status, setStatus] = useState(null)
  const [manual, setManual] = useState(false)
  const [url, setUrl] = useState('http://')
  const [token, setToken] = useState('')
  const busy = useRef(false)

  async function tryPair(pairing) {
    if (busy.current) return
    busy.current = true
    setStatus('Checking connection to the laptop…')
    const result = await ping(pairing)
    if (result.ok) {
      onPaired(pairing)
    } else {
      setStatus(result.reason)
      setTimeout(() => { busy.current = false }, 1500) // allow another scan
    }
  }

  function onScan({ data }) {
    if (busy.current) return
    const pairing = parsePairingQR(data)
    if (!pairing) {
      setStatus("That isn't an FTC Video Analyzer pairing code.")
      return
    }
    tryPair(pairing)
  }

  return (
    <SafeAreaView style={styles.screen}>
      <Text style={styles.title}>Pair with laptop</Text>
      <Muted>On the laptop, open the app and go to <Text style={{ color: colors.text }}>Phone recorder</Text>. Scan the QR code shown there.</Muted>

      {!manual && (
        <View style={styles.scanner}>
          {!permission ? null : !permission.granted ? (
            <View style={styles.center}>
              <Muted style={{ textAlign: 'center', marginBottom: 12 }}>Camera access is needed to scan the code.</Muted>
              <Button title="Allow camera" kind="primary" onPress={requestPermission} />
            </View>
          ) : (
            <CameraView
              style={StyleSheet.absoluteFill}
              facing="back"
              barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
              onBarcodeScanned={onScan}
            />
          )}
        </View>
      )}

      {manual && (
        <Card style={{ marginTop: 16, gap: 12 }}>
          <View>
            <Label>Laptop address</Label>
            <TextInput style={styles.input} value={url} onChangeText={setUrl} autoCapitalize="none"
              autoCorrect={false} keyboardType="url" placeholder="http://192.168.1.20:8765" placeholderTextColor={colors.textMuted} />
          </View>
          <View>
            <Label>Pairing code</Label>
            <TextInput style={styles.input} value={token} onChangeText={setToken} autoCapitalize="none"
              autoCorrect={false} placeholderTextColor={colors.textMuted} />
          </View>
          <Button title="Connect" kind="primary" disabled={!token || url.length < 10}
            onPress={() => tryPair({ url: url.trim().replace(/\/+$/, ''), token: token.trim() })} />
        </Card>
      )}

      {status && <Text style={styles.status}>{status}</Text>}

      <View style={styles.row}>
        <Button title={manual ? 'Scan QR instead' : 'Type it in'} onPress={() => { setManual(!manual); setStatus(null) }} style={{ flex: 1 }} />
        <Button title="Cancel" onPress={onCancel} style={{ flex: 1 }} />
      </View>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg, padding: 20, gap: 8 },
  title: { color: colors.text, fontSize: 22, fontWeight: '700', marginBottom: 4 },
  scanner: { flex: 1, marginTop: 16, borderRadius: 12, overflow: 'hidden', backgroundColor: '#000', minHeight: 260 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 20 },
  status: { color: colors.warning, marginTop: 12, fontSize: 14 },
  row: { flexDirection: 'row', gap: 10, marginTop: 16 },
  input: {
    backgroundColor: colors.surface2, borderColor: colors.borderStrong, borderWidth: 1, borderRadius: 8,
    color: colors.text, paddingHorizontal: 12, height: 44, fontSize: 15,
  },
})
