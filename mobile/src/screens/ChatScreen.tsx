import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FlatList, KeyboardAvoidingView, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as api from '../api';
import { MessageView, LABEL } from '../components/Message';
import { Step, Working, applyStatus } from '../components/Working';
import { C, R } from '../theme';
import type { AnswerValue, Message, Pending } from '../types';

const EXAMPLES = [
  'Fever, headache and body aches since yesterday',
  'Burning when I urinate and going often',
  'Dry cough and sore throat for three days',
];
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export default function ChatScreen({ chatId: initialId, onBack, onExpired }: {
  chatId: number | null; onBack: () => void; onExpired: () => void;
}) {
  const insets = useSafeAreaInsets();
  const listRef = useRef<FlatList<Message>>(null);
  const idRef = useRef<number | null>(initialId);
  const [title, setTitle] = useState('New chat');
  const [messages, setMessages] = useState<Message[]>([]);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [steps, setSteps] = useState<Step[]>([]);
  const [draft, setDraft] = useState('');
  const [input, setInput] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(initialId != null);

  const waitIdle = useCallback(async (id: number, maxMs = 240000) => {
    const t0 = Date.now();
    while (Date.now() - t0 < maxMs) {
      await sleep(1800);
      try { if (!(await api.getChat(id)).chat.busy) return; } catch { /* keep trying */ }
    }
  }, []);

  const loadChat = useCallback(async (id: number) => {
    try {
      let d = await api.getChat(id);
      if (d.chat.busy) { setBusy(true); await waitIdle(id); d = await api.getChat(id); setBusy(false); }
      setTitle(d.chat.title); setPending(d.chat.pending); setMessages(d.messages);
    } catch (e) {
      if (e instanceof api.ApiError && e.status === 401) return onExpired();
      setNotice(e instanceof Error ? e.message : 'Could not load this chat.');
    } finally { setLoading(false); }
  }, [onExpired, waitIdle]);

  useEffect(() => { if (initialId != null) loadChat(initialId); }, [initialId, loadChat]);

  const send = useCallback(async (body: api.MessageBody, shown: string) => {
    if (busy) return;
    setNotice(''); setBusy(true); setSteps([]); setDraft('');
    const optimistic: Message = { id: -Date.now(), role: 'user', kind: body.answer ? 'answer' : 'text', content: shown, payload: null };
    try {
      if (idRef.current == null) idRef.current = (await api.createChat()).id;
      const id = idRef.current;
      setMessages((m) => [...m, optimistic]);
      const final = await api.sendMessage(id, body, {
        onStatus: (e) => setSteps((s) => applyStatus(s, e)),
        onToken: (t) => setDraft((d) => d + t),
      });
      if (final) {
        setMessages((m) => [...m, final.message]); setPending(final.chat.pending);
        if (final.chat.title) setTitle(final.chat.title);
      } else {
        await waitIdle(id); await loadChat(id);   // connection dropped: the server finished the turn anyway
      }
    } catch (e) {
      if (e instanceof api.ApiError && e.status === 401) return onExpired();
      if (e instanceof api.ApiError && e.status === 0) {
        setMessages((m) => m.filter((x) => x.id !== optimistic.id));
        if (body.text) setInput(body.text);
        setNotice(e.message);
      } else if (e instanceof api.ApiError && e.status === 409) {
        setNotice(e.message);
        if (idRef.current != null) { await waitIdle(idRef.current); await loadChat(idRef.current); }
      } else {
        setMessages((m) => [...m, { id: -Date.now() - 1, role: 'assistant', kind: 'error', content: e instanceof Error ? e.message : 'Something went wrong. Please try again.', payload: null }]);
      }
    } finally { setBusy(false); setSteps([]); setDraft(''); }
  }, [busy, loadChat, onExpired, waitIdle]);

  const submit = () => {
    const t = input.trim();
    if (!t || busy) return;
    setInput('');
    send({ text: t }, t);
  };
  const answer = (symptom: string, value: AnswerValue) => send({ text: '', answer: { symptom, value } }, LABEL[value]);

  const lastQuestionId = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === 'assistant') return messages[i].kind === 'question' ? messages[i].id : null;
    return null;
  }, [messages]);

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: C.mist }} behavior="padding">
      <View style={[s.header, { paddingTop: insets.top + 8 }]}>
        <Pressable onPress={busy ? undefined : onBack} accessibilityRole="button" accessibilityLabel="Back to chats" hitSlop={12} style={s.back}><Text style={s.backText}>‹</Text></Pressable>
        <Text style={s.title} numberOfLines={1}>{title}</Text>
      </View>

      <FlatList
        ref={listRef} data={messages} keyExtractor={(m) => String(m.id)}
        contentContainerStyle={{ padding: 14, gap: 16, flexGrow: 1 }} keyboardShouldPersistTaps="handled"
        onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
        ListEmptyComponent={loading ? null : (
          <View style={{ paddingTop: 24 }}>
            <Text style={s.h1}>What are you feeling right now?</Text>
            <Text style={s.lead}>Describe it in your own words. I will ask a few short questions, then show the conditions that fit best, with plain-language information and when to see a doctor.</Text>
            <Text style={s.try}>You could start with:</Text>
            {EXAMPLES.map((t) => <Pressable key={t} onPress={() => setInput(t)} style={s.example} accessibilityRole="button"><Text style={s.exampleText}>{t}</Text></Pressable>)}
          </View>
        )}
        renderItem={({ item, index }) => {
          const nxt = messages[index + 1];
          const answered = item.kind === 'question' && nxt?.role === 'user' && nxt.kind === 'answer' ? (nxt.payload?.answer?.value as AnswerValue | undefined) ?? null : null;
          return <MessageView m={item} answered={answered}
            activeQuestion={!busy && item.id === lastQuestionId && pending?.symptom === item.payload?.symptom} onAnswer={answer} />;
        }}
        ListFooterComponent={busy ? <View style={{ marginTop: 16 }}><Working steps={steps} draft={draft} /></View> : null}
      />

      {notice ? <View style={s.notice} accessibilityRole="alert"><Text style={s.noticeText}>{notice}</Text></View> : null}
      <View style={[s.composer, { paddingBottom: Math.max(insets.bottom, 10) }]}>
        <View style={s.box}>
          <TextInput value={input} onChangeText={setInput} editable={!busy} multiline maxLength={1500}
            placeholder="Describe how you feel, in your own words" placeholderTextColor={C.ink300} style={s.input} accessibilityLabel="Describe your symptoms" />
          <Pressable onPress={submit} disabled={busy || !input.trim()} accessibilityRole="button" accessibilityLabel="Send message"
            style={[s.send, (busy || !input.trim()) && { opacity: 0.4 }]}><Text style={s.sendText}>↑</Text></Pressable>
        </View>
        <Text style={s.fine}>General information, not a diagnosis. In an emergency call 112.</Text>
      </View>
    </KeyboardAvoidingView>
  );
}

const s = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 8, paddingBottom: 10, backgroundColor: C.white, borderBottomWidth: 1, borderBottomColor: C.ink200 },
  back: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center' },
  backText: { fontSize: 34, color: C.ink, marginTop: -4 },
  title: { flex: 1, fontSize: 18, fontWeight: '800', color: C.ink },
  h1: { fontSize: 28, fontWeight: '800', color: C.ink, letterSpacing: -0.5, lineHeight: 33 },
  lead: { marginTop: 10, fontSize: 15.5, lineHeight: 23, color: C.ink500 },
  try: { marginTop: 22, marginBottom: 8, fontSize: 13.5, color: C.ink400 },
  example: { backgroundColor: C.white, borderWidth: 1, borderColor: C.ink200, borderRadius: R.md, paddingHorizontal: 14, paddingVertical: 13, marginBottom: 8 },
  exampleText: { fontSize: 15, color: C.ink },
  notice: { marginHorizontal: 12, marginBottom: 6, backgroundColor: C.signal50, borderRadius: 10, padding: 10 },
  noticeText: { color: C.signal700, fontSize: 13.5, lineHeight: 19 },
  composer: { backgroundColor: C.mist, paddingHorizontal: 12, paddingTop: 8, borderTopWidth: 1, borderTopColor: 'rgba(213,225,229,0.8)' },
  box: { flexDirection: 'row', alignItems: 'flex-end', gap: 8, backgroundColor: C.white, borderWidth: 1, borderColor: C.ink200, borderRadius: 18, paddingLeft: 14, paddingRight: 6, paddingVertical: 6 },
  input: { flex: 1, maxHeight: 130, fontSize: 16, lineHeight: 22, color: C.ink, paddingVertical: 6 },
  send: { width: 40, height: 40, borderRadius: 12, backgroundColor: C.tide, alignItems: 'center', justifyContent: 'center' },
  sendText: { color: C.white, fontSize: 22, fontWeight: '800', marginTop: -2 },
  fine: { textAlign: 'center', fontSize: 11.5, color: C.ink400, marginTop: 6 },
});
