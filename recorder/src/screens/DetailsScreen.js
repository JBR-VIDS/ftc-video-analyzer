import { useState } from 'react'
import { KeyboardAvoidingView, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'
import { colors } from '../theme'
import { Button, Card, Label, Muted } from '../ui'

// "Q12" -> "Q13", so recording back-to-back matches is quick.
function nextLabel(label) {
  const m = /^(.*?)(\d+)$/.exec(label || '')
  return m ? `${m[1]}${Number(m[2]) + 1}` : ''
}

export default function DetailsScreen({ last, onStart, onCancel }) {
  const [teamNumber, setTeamNumber] = useState(last?.teamNumber ? String(last.teamNumber) : '')
  const [matchLabel, setMatchLabel] = useState(nextLabel(last?.matchLabel))
  const [alliance, setAlliance] = useState(last?.alliance ?? 'red')
  const [competition, setCompetition] = useState(last?.competition ?? '')

  const team = Number(teamNumber)
  const valid = Number.isInteger(team) && team >= 1 && team <= 99999 && matchLabel.trim().length > 0

  return (
    <SafeAreaView style={styles.screen}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior="height">
        <ScrollView contentContainerStyle={{ gap: 14, paddingBottom: 24 }} keyboardShouldPersistTaps="handled">
          <Text style={styles.title}>Match details</Text>
          <Muted>Which robot is this video for? Use team numbers only, no names.</Muted>
          <Card style={{ gap: 14 }}>
            <View>
              <Label>Team number</Label>
              <TextInput style={styles.input} value={teamNumber} onChangeText={setTeamNumber}
                keyboardType="number-pad" placeholder="16311" placeholderTextColor={colors.textMuted} maxLength={5} />
            </View>
            <View>
              <Label>Match</Label>
              <TextInput style={styles.input} value={matchLabel} onChangeText={setMatchLabel}
                autoCapitalize="characters" placeholder="Q12" placeholderTextColor={colors.textMuted} maxLength={40} />
            </View>
            <View>
              <Label>Alliance</Label>
              <View style={styles.segment}>
                {['red', 'blue'].map((a) => (
                  <Pressable key={a} onPress={() => setAlliance(a)} accessibilityRole="radio"
                    accessibilityState={{ selected: alliance === a }}
                    style={[styles.segBtn, alliance === a && { backgroundColor: a === 'red' ? '#3a1d1e' : '#16273d', borderColor: a === 'red' ? colors.red : colors.blue }]}>
                    <Text style={[styles.segText, alliance === a && { color: a === 'red' ? colors.red : colors.blue }]}>
                      {a === 'red' ? 'Red' : 'Blue'}
                    </Text>
                  </Pressable>
                ))}
              </View>
            </View>
            <View>
              <Label>Competition (optional)</Label>
              <TextInput style={styles.input} value={competition} onChangeText={setCompetition}
                placeholder="League Meet 2" placeholderTextColor={colors.textMuted} maxLength={120} />
            </View>
          </Card>
          <Button title="Open camera" kind="primary" big disabled={!valid}
            onPress={() => onStart({ teamNumber: team, matchLabel: matchLabel.trim(), alliance, competition: competition.trim() })} />
          <Button title="Cancel" onPress={onCancel} />
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg, paddingHorizontal: 20, paddingTop: 20 },
  title: { color: colors.text, fontSize: 22, fontWeight: '700' },
  input: {
    backgroundColor: colors.surface2, borderColor: colors.borderStrong, borderWidth: 1, borderRadius: 8,
    color: colors.text, paddingHorizontal: 12, height: 46, fontSize: 16,
  },
  segment: { flexDirection: 'row', gap: 10 },
  segBtn: { flex: 1, height: 46, borderRadius: 8, borderWidth: 1, borderColor: colors.borderStrong,
    backgroundColor: colors.surface2, alignItems: 'center', justifyContent: 'center' },
  segText: { color: colors.textSecondary, fontWeight: '600', fontSize: 15 },
})
