import { Alert, FlatList, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'
import { colors } from '../theme'
import { Button, Card, Muted } from '../ui'

const fmtSize = (b) => (b == null ? '' : b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round(b / 1e6)} MB`)
const fmtDur = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`

function StatusText({ item }) {
  if (item.status === 'uploading') return <Text style={[styles.status, { color: colors.accent }]}>Uploading {Math.round((item.progress ?? 0) * 100)}%</Text>
  if (item.status === 'uploaded') return <Text style={[styles.status, { color: colors.good }]}>On laptop ✓</Text>
  if (item.status === 'failed') return <Text style={[styles.status, { color: colors.critical }]} numberOfLines={2}>{item.error || 'Upload failed'}</Text>
  return <Text style={[styles.status, { color: colors.warning }]}>Waiting to upload</Text>
}

export default function HomeScreen({ pairing, connection, queue, uploading, onPair, onUnpair, onCheck, onRecord, onUpload, onUploadAll, onDelete, onClearUploaded }) {
  const pending = queue.filter((q) => q.status !== 'uploaded')
  const uploadedCount = queue.length - pending.length

  function confirmDelete(item) {
    const warning = item.status === 'uploaded'
      ? 'It is already on the laptop.'
      : 'It has NOT been uploaded to the laptop yet. This video will be lost.'
    Alert.alert('Delete recording from this phone?', warning, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Delete', style: 'destructive', onPress: () => onDelete(item.captureId) },
    ])
  }

  const header = (
    <View style={{ gap: 14, marginBottom: 14 }}>
      <View>
        <Text style={styles.title}>FTC Recorder</Text>
        <Muted>Films matches and sends them to your laptop for analysis.</Muted>
      </View>

      <Card style={{ gap: 10 }}>
        <Text style={styles.cardTitle}>Laptop</Text>
        {!pairing ? (
          <>
            <Muted>Not paired. Open the laptop app and go to Phone recorder.</Muted>
            <Button title="Pair with laptop" kind="primary" onPress={onPair} />
          </>
        ) : (
          <>
            <Text style={{ color: connection?.ok ? colors.good : colors.warning, fontWeight: '600' }}>
              {connection == null ? 'Checking…' : connection.ok ? '● Connected' : '● Not reachable'}
            </Text>
            <Muted>{connection && !connection.ok ? connection.reason : pairing.url}</Muted>
            <View style={styles.row}>
              <Button title="Check again" onPress={onCheck} style={{ flex: 1 }} />
              <Button title="Re-pair" onPress={onPair} style={{ flex: 1 }} />
            </View>
            <Text style={styles.link} onPress={() => Alert.alert('Forget this laptop?', '', [
              { text: 'Cancel', style: 'cancel' }, { text: 'Forget', style: 'destructive', onPress: onUnpair }])}>
              Forget laptop
            </Text>
          </>
        )}
      </Card>

      <Button title="● Record a match" kind="primary" big onPress={onRecord} />

      <Card style={{ gap: 4 }}>
        <Text style={styles.cardTitle}>Filming rules</Text>
        <Muted>Tripod, as high as you can get it, landscape. The whole field in frame with all four corners visible.
          Start before the match, stop after it ends. Don't touch or zoom while recording.</Muted>
      </Card>

      <View style={[styles.row, { alignItems: 'center' }]}>
        <Text style={[styles.cardTitle, { flex: 1 }]}>Recordings ({queue.length})</Text>
        {pending.length > 0 && pairing && (
          <Button title={uploading ? 'Uploading…' : `Upload ${pending.length}`} disabled={uploading} onPress={onUploadAll} />
        )}
      </View>
      {queue.length === 0 && <Muted>No recordings yet.</Muted>}
    </View>
  )

  return (
    <SafeAreaView style={styles.screen}>
      <FlatList
        data={queue}
        keyExtractor={(q) => q.captureId}
        ListHeaderComponent={header}
        contentContainerStyle={{ padding: 20, paddingBottom: 40 }}
        ItemSeparatorComponent={() => <View style={{ height: 10 }} />}
        renderItem={({ item }) => (
          <Card style={{ gap: 6 }}>
            <View style={[styles.row, { alignItems: 'center' }]}>
              <View style={[styles.dot, { backgroundColor: item.alliance === 'red' ? colors.red : colors.blue }]} />
              <Text style={styles.itemTitle}>{item.teamNumber} · {item.matchLabel}</Text>
              <Text style={styles.meta}>{fmtDur(item.durationS)} · {fmtSize(item.sizeBytes)}</Text>
            </View>
            <Muted>{new Date(item.recordedAt).toLocaleString()}{item.competition ? ` · ${item.competition}` : ''}</Muted>
            {item.cameraMoved && (
              <Text style={{ color: colors.warning, fontSize: 13 }}>Phone moved ~{Math.round(item.movedSeconds)}s during recording</Text>
            )}
            <StatusText item={item} />
            <View style={styles.row}>
              {item.status !== 'uploaded' && item.status !== 'uploading' && pairing && (
                <Button title={item.status === 'failed' ? 'Retry' : 'Upload'} onPress={() => onUpload(item.captureId)}
                  disabled={uploading} style={{ flex: 1 }} />
              )}
              {item.status !== 'uploading' && (
                <Button title="Delete" onPress={() => confirmDelete(item)} style={{ flex: 1 }} />
              )}
            </View>
          </Card>
        )}
        ListFooterComponent={uploadedCount > 0 ? (
          <Button title={`Free up space: remove ${uploadedCount} uploaded`} onPress={onClearUploaded} style={{ marginTop: 16 }} />
        ) : null}
      />
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  title: { color: colors.text, fontSize: 24, fontWeight: '700', marginBottom: 2 },
  cardTitle: { color: colors.text, fontSize: 16, fontWeight: '600' },
  row: { flexDirection: 'row', gap: 10 },
  link: { color: colors.textMuted, fontSize: 13, textDecorationLine: 'underline' },
  dot: { width: 10, height: 10, borderRadius: 5 },
  itemTitle: { color: colors.text, fontSize: 16, fontWeight: '600', flex: 1 },
  meta: { color: colors.textSecondary, fontSize: 13, fontVariant: ['tabular-nums'] },
  status: { fontSize: 13, fontWeight: '600' },
})
