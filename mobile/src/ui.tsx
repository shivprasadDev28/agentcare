import React, { useState } from 'react';
import { ActivityIndicator, Pressable, StyleProp, StyleSheet, Text, TextInput, TextInputProps, View, ViewStyle } from 'react-native';
import Svg, { Circle, Path } from 'react-native-svg';
import { C, R } from './theme';

export const cap = (s?: string) => (s ? s[0].toUpperCase() + s.slice(1) : '');
export const pct = (p: number) => `${Math.round(p * 1000) / 10}%`.replace(/\.0%$/, '%');

export function Logo({ size = 24, color = C.white }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={1.9} strokeLinecap="round">
      <Circle cx={4.5} cy={12} r={2.3} fill={color} stroke="none" />
      <Path d="M6.8 12H10c3 0 3-6 6-6h1.2M10 12c3 0 3 6 6 6h1.2" />
      <Circle cx={19.3} cy={6} r={2.2} />
      <Circle cx={19.3} cy={18} r={2.2} />
    </Svg>
  );
}

export function Button({ label, onPress, busy, disabled, tone = 'primary', style }: {
  label: string; onPress: () => void; busy?: boolean; disabled?: boolean; tone?: 'primary' | 'ghost' | 'danger'; style?: StyleProp<ViewStyle>;
}) {
  const off = disabled || busy;
  const bg = tone === 'primary' ? C.tide : tone === 'danger' ? C.signal : 'transparent';
  const fg = tone === 'ghost' ? C.ink700 : C.white;
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ disabled: !!off, busy: !!busy }} onPress={off ? undefined : onPress}
      style={({ pressed }) => [s.btn, { backgroundColor: bg, opacity: off ? 0.55 : pressed ? 0.85 : 1 }, tone === 'ghost' && { borderWidth: 1, borderColor: C.ink200 }, style]}>
      {busy ? <ActivityIndicator color={fg} /> : <Text style={[s.btnText, { color: fg }]}>{label}</Text>}
    </Pressable>
  );
}

export function Field({ label, error, ...props }: TextInputProps & { label: string; error?: boolean }) {
  const [focus, setFocus] = useState(false);
  return (
    <View style={{ marginBottom: 14 }}>
      <Text style={s.label}>{label}</Text>
      <TextInput
        placeholderTextColor={C.ink300} autoCapitalize="none" {...props}
        onFocus={(e) => { setFocus(true); props.onFocus?.(e); }} onBlur={(e) => { setFocus(false); props.onBlur?.(e); }}
        style={[s.input, focus && { borderColor: C.tide }, error && { borderColor: C.signal }]}
      />
    </View>
  );
}

export function Chip({ label, selected, onPress }: { label: string; selected?: boolean; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityState={{ selected: !!selected }}
      style={[s.chip, selected && { backgroundColor: C.tide, borderColor: C.tide }]}>
      <Text style={[s.chipText, selected && { color: C.white }]}>{label}</Text>
    </Pressable>
  );
}

/** Collapsible section. */
export function Accordion({ title, sub, children, open: initial = false }: { title: string; sub?: string; children: React.ReactNode; open?: boolean }) {
  const [open, setOpen] = useState(initial);
  return (
    <View style={s.acc}>
      <Pressable onPress={() => setOpen(!open)} accessibilityRole="button" accessibilityState={{ expanded: open }} style={s.accHead}>
        <Text style={[s.chev, open && { transform: [{ rotate: '90deg' }] }]}>›</Text>
        <Text style={s.accTitle}>{title}</Text>
        {sub ? <Text style={s.accSub}>{sub}</Text> : null}
      </Pressable>
      {open ? <View style={s.accBody}>{children}</View> : null}
    </View>
  );
}

const s = StyleSheet.create({
  btn: { minHeight: 48, borderRadius: R.sm, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 18 },
  btnText: { fontSize: 16, fontWeight: '700' },
  label: { fontSize: 13.5, fontWeight: '600', color: C.ink600, marginBottom: 6 },
  input: { minHeight: 48, borderWidth: 1.5, borderColor: C.ink200, borderRadius: R.sm, paddingHorizontal: 14, fontSize: 16, color: C.ink, backgroundColor: C.white },
  chip: { paddingHorizontal: 14, paddingVertical: 9, borderRadius: 999, borderWidth: 1, borderColor: C.ink200, backgroundColor: C.white },
  chipText: { fontSize: 14.5, fontWeight: '600', color: C.ink700 },
  acc: { borderWidth: 1, borderColor: C.ink200, borderRadius: 12, backgroundColor: C.white, overflow: 'hidden' },
  accHead: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 12, paddingVertical: 12, gap: 8 },
  chev: { fontSize: 20, color: C.ink300, width: 14, textAlign: 'center', lineHeight: 22 },
  accTitle: { flex: 1, fontSize: 14.5, fontWeight: '700', color: C.ink700 },
  accSub: { fontSize: 12, color: C.ink400 },
  accBody: { paddingHorizontal: 14, paddingBottom: 12 },
});
