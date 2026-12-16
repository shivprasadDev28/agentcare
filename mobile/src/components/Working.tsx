import React from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';
import { C, R } from '../theme';
import type { StatusEvent } from '../types';

export interface Step { step: string; label: string; done: boolean; ms?: number }

/** Applies a status event to the step list (returns a new list). */
export function applyStatus(steps: Step[], e: StatusEvent): Step[] {
  if (e.phase === 'start') return [...steps, { step: e.step, label: e.label, done: false }];
  const i = steps.map((x) => x.step).lastIndexOf(e.step);
  if (i < 0) return steps;
  const copy = steps.slice();
  copy[i] = { ...copy[i], done: true, ms: e.ms };
  return copy;
}

const fmt = (ms?: number) => (ms == null ? '' : ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`);

export function Working({ steps, draft }: { steps: Step[]; draft: string }) {
  return (
    <View style={s.box} accessibilityLiveRegion="polite" accessibilityLabel="The assistant is working">
      <Text style={s.title}>Working on it</Text>
      {steps.length === 0 ? <ActivityIndicator color={C.tide} style={{ alignSelf: 'flex-start', marginVertical: 4 }} /> : null}
      {steps.map((st, i) => (
        <View key={i} style={s.row}>
          <View style={s.mark}>{st.done ? <Text style={s.check}>✓</Text> : <ActivityIndicator size="small" color={C.tide} />}</View>
          <Text style={s.label}>{st.label}</Text>
          <Text style={s.ms}>{fmt(st.ms)}</Text>
        </View>
      ))}
      {draft ? (
        <View style={{ marginTop: 10 }}>
          <Text style={s.hint}>Draft summary. It is checked against the knowledge base before you see the final version.</Text>
          <Text style={s.draft}>{draft}</Text>
        </View>
      ) : null}
    </View>
  );
}

const s = StyleSheet.create({
  box: { backgroundColor: C.white, borderWidth: 1, borderColor: C.ink200, borderRadius: R.md, padding: 14 },
  title: { fontSize: 13.5, fontWeight: '700', color: C.ink600, marginBottom: 8 },
  row: { flexDirection: 'row', alignItems: 'center', paddingVertical: 3.5, gap: 10 },
  mark: { width: 18, height: 18, alignItems: 'center', justifyContent: 'center' },
  check: { width: 16, height: 16, borderRadius: 8, backgroundColor: C.tide, color: C.white, fontSize: 10, textAlign: 'center', lineHeight: 16, overflow: 'hidden', fontWeight: '800' },
  label: { flex: 1, fontSize: 14.5, color: C.ink600 },
  ms: { fontSize: 12, color: C.ink300 },
  hint: { fontSize: 12, color: C.ink400, marginBottom: 4 },
  draft: { fontSize: 15, lineHeight: 22, color: C.ink600 },
});
