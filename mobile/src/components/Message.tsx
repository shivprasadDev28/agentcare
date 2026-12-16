import React, { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { sendFeedback } from '../api';
import { C, R } from '../theme';
import type { AnswerValue, Message as Msg, ResultPayload, TopItem } from '../types';
import { Accordion, Logo, cap, pct } from '../ui';

const OPTIONS: { label: string; value: AnswerValue }[] = [
  { label: 'Yes', value: 'yes' }, { label: 'No', value: 'no' }, { label: 'Not sure', value: 'unsure' },
];
const LABEL: Record<AnswerValue, string> = { yes: 'Yes', no: 'No', unsure: 'Not sure' };

function AssistantRow({ children }: { children: React.ReactNode }) {
  return (
    <View style={s.row}>
      <View style={s.avatar}><Logo size={17} /></View>
      <View style={{ flex: 1, gap: 10 }}>{children}</View>
    </View>
  );
}

function AlertBox({ level, title, text }: { level?: string; title: string; text: string }) {
  const crisis = level === 'crisis';
  return (
    <View accessibilityRole="alert" style={[s.alert, crisis ? { borderColor: C.tide, backgroundColor: C.tide50 } : { borderColor: C.signal, backgroundColor: C.signal50 }]}>
      <Text style={[s.alertTitle, { color: crisis ? C.tide700 : C.signal700 }]}>{title}</Text>
      <Text style={s.alertText}>{text}</Text>
    </View>
  );
}

function Sources({ items }: { items?: { id: string; title: string }[] }) {
  if (!items || !items.length) return null;
  return <View style={s.chips}>{items.map((x) => <Text key={x.id} style={s.chip}>{cap(x.title)}</Text>)}</View>;
}

function Bar({ p, top }: { p: number; top: boolean }) {
  return (
    <View style={s.barBg}><View style={[s.barFill, { width: `${Math.max(2, p * 100)}%`, backgroundColor: top ? C.tide : C.ink300 }]} /></View>
  );
}

function Why({ t }: { t: TopItem }) {
  const ev = t.evidence ?? [], miss = t.typical_not_reported ?? [];
  if (!ev.length && !miss.length) return null;
  return (
    <Accordion title="Why this fits">
      {ev.map((e) => (
        <Text key={e.symptom} style={s.small}>
          <Text style={{ fontWeight: '700', color: C.ink }}>{cap(e.symptom)}</Text>
          {` appears in about ${pct(e.rate)} of cases${e.lift >= 1.3 ? ', and points toward this more than the alternatives' : ''}.`}
        </Text>
      ))}
      {miss.length ? <Text style={[s.small, { marginTop: 6 }]}>{'Often also seen: ' + miss.map((x) => `${x.symptom} (${pct(x.rate)})`).join(', ') + '.'}</Text> : null}
    </Accordion>
  );
}

function Feedback({ id }: { id: number }) {
  const [done, setDone] = useState(false);
  if (done) return <Text style={s.tiny}>Thanks for the feedback.</Text>;
  const rate = async (r: 1 | -1) => { try { await sendFeedback(id, r); setDone(true); } catch { /* ignore */ } };
  return (
    <View style={{ flexDirection: 'row', gap: 6 }}>
      <Pressable accessibilityLabel="This was helpful" onPress={() => rate(1)} style={s.fb}><Text style={s.fbText}>Helpful</Text></Pressable>
      <Pressable accessibilityLabel="This was not helpful" onPress={() => rate(-1)} style={s.fb}><Text style={s.fbText}>Not helpful</Text></Pressable>
    </View>
  );
}

function Result({ m }: { m: Msg }) {
  const p = (m.payload ?? {}) as ResultPayload;
  const tone = p.confidence_label === 'high' ? { bg: C.tide, fg: C.white } : p.confidence_label === 'moderate' ? { bg: C.tide100, fg: C.tide700 } : { bg: C.triage100, fg: C.triage700 };
  const llm = p.llm, v = llm?.verification;
  const provenance = llm?.used
    ? `Summary written by ${llm.model} and checked against the knowledge base${v ? ` (kept ${v.kept} of ${v.sentences_in} sentences)` : ''}.`
    : 'Summary built directly from the knowledge base (the language model was not used for this answer).';
  return (
    <AssistantRow>
      {(p.alerts ?? []).map((a, i) => <AlertBox key={i} level="emergency" title={a.title} text={a.advice} />)}
      <Text style={s.prose}>{p.summary || m.content}</Text>

      <View style={s.card}>
        <View style={s.cardHead}>
          <Text style={s.cardTitle}>Possibilities that fit your symptoms</Text>
          <Text style={[s.pill, { backgroundColor: tone.bg, color: tone.fg }]}>{`${cap(p.confidence_label)} confidence`}</Text>
        </View>
        <Text style={s.tiny}>{`${p.models_agreeing} of ${p.n_models} models agree on the first one. Percentages are calibrated estimates, not diagnoses.`}</Text>
        {(p.top ?? []).map((t, i) => (
          <View key={t.disease} style={[s.diff, i > 0 && { borderTopWidth: 1, borderTopColor: C.ink100 }]}>
            <View style={{ flexDirection: 'row', alignItems: 'baseline', gap: 10 }}>
              <Text style={[i === 0 ? s.top1 : s.topN, { flex: 1 }]}>{cap(t.disease)}</Text>
              <Text style={s.pct}>{pct(t.prob)}</Text>
            </View>
            <Text style={[s.tiny, { marginBottom: 6 }]}>{cap(t.category)}</Text>
            <Bar p={t.prob} top={i === 0} />
            <View style={{ marginTop: 8 }}><Why t={t} /></View>
          </View>
        ))}
      </View>

      <Text style={s.cardTitle}>{`About ${p.top?.[0]?.disease ?? 'this condition'}`}</Text>
      {p.curated_card === false ? <Text style={s.tiny}>This condition has no written guide in my knowledge base yet, so the information below is limited. A doctor can tell you more.</Text> : null}
      {(p.sections ?? []).map((sec, i) => (
        <Accordion key={sec.source + i} title={sec.title} open={i === 0}><Text style={s.small}>{sec.text}</Text></Accordion>
      ))}

      {(p.model_votes ?? []).length ? (
        <Accordion title="How each model voted">
          {p.model_votes!.map((vt) => (
            <View key={vt.model} style={s.kv}><Text style={[s.small, { flex: 1 }]}>{vt.model}</Text><Text style={s.small}>{`${cap(vt.top)} ${pct(vt.prob)}`}</Text></View>
          ))}
        </Accordion>
      ) : null}
      {(p.trace ?? []).length ? (
        <Accordion title="Agent steps" sub={`${p.questions_asked} follow-up question${p.questions_asked === 1 ? '' : 's'}`}>
          {p.trace!.map((t, i) => (
            <View key={i} style={s.kv}><Text style={[s.small, { flex: 1 }]}>{t.label}</Text><Text style={s.tiny}>{t.ms >= 1000 ? `${(t.ms / 1000).toFixed(1)} s` : `${t.ms} ms`}</Text></View>
          ))}
        </Accordion>
      ) : null}
      <Sources items={p.sources} />
      <Text style={s.tiny}>{provenance}</Text>
      <View style={s.disclaimer}><Text style={s.disclaimerText}>{p.disclaimer}</Text></View>
      {m.id ? <Feedback id={m.id} /> : null}
    </AssistantRow>
  );
}

export function MessageView({ m, activeQuestion, answered, onAnswer }: {
  m: Msg; activeQuestion: boolean; answered: AnswerValue | null; onAnswer: (symptom: string, v: AnswerValue) => void;
}) {
  if (m.role === 'user') {
    return <View style={s.userRow}><View style={s.bubble}><Text style={s.bubbleText}>{m.content}</Text></View></View>;
  }
  const p = m.payload ?? {};
  switch (m.kind) {
    case 'question':
      return (
        <AssistantRow>
          <Text style={s.prose}>{m.content}</Text>
          {p.progress ? <Text style={s.tiny}>{`Question ${p.progress.asked} of up to ${p.progress.max}`}</Text> : null}
          <View style={s.chips}>
            {OPTIONS.map((o) => {
              const chosen = answered === o.value;
              return (
                <Pressable key={o.value} disabled={!activeQuestion} accessibilityRole="button" onPress={() => onAnswer(p.symptom, o.value)}
                  style={[s.qBtn, chosen && { backgroundColor: C.tide, borderColor: C.tide }, !activeQuestion && !chosen && { opacity: 0.45 }]}>
                  <Text style={[s.qText, chosen && { color: C.white }]}>{o.label}</Text>
                </Pressable>
              );
            })}
          </View>
          {(p.leading ?? []).length ? (
            <Accordion title="What I am considering so far" sub="updates as you answer">
              {p.leading.map((l: { disease: string; prob: number }) => (
                <View key={l.disease} style={s.kv}><Text style={[s.small, { flex: 1 }]}>{cap(l.disease)}</Text><Text style={s.tiny}>{pct(l.prob)}</Text></View>
              ))}
            </Accordion>
          ) : null}
        </AssistantRow>
      );
    case 'result': return <Result m={m} />;
    case 'answer': return <AssistantRow><Text style={s.prose}>{m.content}</Text><Sources items={p.sources} /></AssistantRow>;
    case 'alert': return <AssistantRow><AlertBox level={p.level} title={p.title ?? 'Please read this'} text={m.content} /></AssistantRow>;
    case 'error': return <AssistantRow><View style={s.err}><Text style={s.errText}>{m.content}</Text></View></AssistantRow>;
    default: return <AssistantRow><Text style={s.prose}>{m.content}</Text></AssistantRow>;
  }
}

export { LABEL };

const s = StyleSheet.create({
  row: { flexDirection: 'row', gap: 10, alignItems: 'flex-start' },
  avatar: { width: 30, height: 30, borderRadius: 15, backgroundColor: C.tide, alignItems: 'center', justifyContent: 'center', marginTop: 2 },
  userRow: { alignItems: 'flex-end' },
  bubble: { maxWidth: '85%', backgroundColor: C.tide, paddingHorizontal: 14, paddingVertical: 10, borderRadius: 16, borderBottomRightRadius: 5 },
  bubbleText: { color: C.white, fontSize: 16, lineHeight: 22 },
  prose: { fontSize: 16, lineHeight: 24, color: C.ink },
  small: { fontSize: 14.5, lineHeight: 21, color: C.ink600 },
  tiny: { fontSize: 12.5, lineHeight: 18, color: C.ink400 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: { fontSize: 12, color: C.ink500, backgroundColor: C.ink100, paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999, overflow: 'hidden' },
  qBtn: { paddingHorizontal: 18, paddingVertical: 10, borderRadius: 999, borderWidth: 1, borderColor: 'rgba(11,122,117,0.4)', backgroundColor: C.white },
  qText: { fontSize: 15, fontWeight: '700', color: C.tide700 },
  alert: { borderWidth: 2, borderRadius: R.md, padding: 14 },
  alertTitle: { fontSize: 17, fontWeight: '800' },
  alertText: { marginTop: 6, fontSize: 15, lineHeight: 22, color: C.ink },
  card: { backgroundColor: C.white, borderWidth: 1, borderColor: C.ink200, borderRadius: R.md, padding: 14 },
  cardHead: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8, marginBottom: 4 },
  cardTitle: { fontSize: 17, fontWeight: '800', color: C.ink },
  pill: { fontSize: 12, fontWeight: '700', paddingHorizontal: 10, paddingVertical: 3, borderRadius: 999, overflow: 'hidden' },
  diff: { paddingTop: 12, marginTop: 12 },
  top1: { fontSize: 18, fontWeight: '800', color: C.ink },
  topN: { fontSize: 15.5, fontWeight: '700', color: C.ink },
  pct: { fontSize: 15.5, fontWeight: '800', color: C.ink },
  barBg: { height: 8, borderRadius: 4, backgroundColor: C.ink100, overflow: 'hidden' },
  barFill: { height: 8, borderRadius: 4 },
  kv: { flexDirection: 'row', gap: 10, paddingVertical: 2 },
  disclaimer: { backgroundColor: C.triage50, borderWidth: 1, borderColor: 'rgba(243,201,127,0.7)', borderRadius: 10, padding: 12 },
  disclaimerText: { fontSize: 13.5, lineHeight: 19, color: C.ink600 },
  fb: { paddingHorizontal: 12, paddingVertical: 7, borderRadius: 8, backgroundColor: C.ink100 },
  fbText: { fontSize: 13, color: C.ink500, fontWeight: '600' },
  err: { backgroundColor: C.signal50, borderWidth: 1, borderColor: 'rgba(194,59,46,0.3)', borderRadius: 12, padding: 12 },
  errText: { color: C.signal700, fontSize: 15 },
});
