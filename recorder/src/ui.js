import { Pressable, StyleSheet, Text, View } from 'react-native'
import { colors } from './theme'

export function Button({ title, onPress, kind = 'default', disabled, style, big }) {
  const bg = kind === 'primary' ? colors.accent : kind === 'danger' ? colors.critical : colors.surface2
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      style={({ pressed }) => [
        styles.btn, big && styles.big,
        { backgroundColor: bg, borderColor: kind === 'default' ? colors.borderStrong : bg },
        (pressed || disabled) && { opacity: disabled ? 0.45 : 0.8 },
        style,
      ]}>
      <Text style={[styles.btnText, big && { fontSize: 17 }]}>{title}</Text>
    </Pressable>
  )
}

export function Card({ children, style }) {
  return <View style={[styles.card, style]}>{children}</View>
}

export function Label({ children }) {
  return <Text style={styles.label}>{children}</Text>
}

export function Muted({ children, style }) {
  return <Text style={[styles.muted, style]}>{children}</Text>
}

const styles = StyleSheet.create({
  btn: { height: 44, borderRadius: 8, paddingHorizontal: 16, alignItems: 'center', justifyContent: 'center', borderWidth: 1 },
  big: { height: 56 },
  btnText: { color: '#fff', fontWeight: '600', fontSize: 15 },
  card: { backgroundColor: colors.surface1, borderColor: colors.border, borderWidth: 1, borderRadius: 10, padding: 16 },
  label: { color: colors.textSecondary, fontSize: 13, fontWeight: '500', marginBottom: 6 },
  muted: { color: colors.textSecondary, fontSize: 13, lineHeight: 19 },
})
