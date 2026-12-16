import React, { useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as api from '../api';
import { C } from '../theme';
import type { User } from '../types';
import { Button, Chip, Field, Logo } from '../ui';

const GENDERS = [
  { label: 'Female', value: 'female' }, { label: 'Male', value: 'male' },
  { label: 'Other', value: 'other' }, { label: 'Prefer not to say', value: 'prefer_not_to_say' },
];

export default function AuthScreen({ onAuthed }: { onAuthed: (u: User) => void }) {
  const insets = useSafeAreaInsets();
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [age, setAge] = useState('');
  const [gender, setGender] = useState('female');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const reg = mode === 'register';

  const submit = async () => {
    setError('');
    const em = email.trim();
    if (!em || !password) return setError('Enter your email and password.');
    if (reg) {
      const a = parseInt(age, 10);
      if (!name.trim()) return setError('Enter your name.');
      if (!Number.isFinite(a) || a < 0 || a > 120) return setError('Enter a valid age between 0 and 120.');
      if (password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) return setError('Use a password with at least 8 characters, including a letter and a number.');
    }
    setBusy(true);
    try {
      if (reg) await api.register({ name: name.trim(), email: em, password, age: parseInt(age, 10), gender });
      onAuthed(await api.login(em, password));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong. Try again.');
      setBusy(false);
    }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: C.mist }} behavior="padding">
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ padding: 22, paddingTop: insets.top + 28, paddingBottom: insets.bottom + 24 }}>
        <View style={s.brand}><View style={s.mark}><Logo size={22} /></View><Text style={s.brandText}>AgentCare</Text></View>
        <Text style={s.h1}>{reg ? 'Create your account' : 'Welcome back'}</Text>
        <Text style={s.sub}>{reg ? 'Your age and gender help me tailor the information. They stay on your own server.' : 'Sign in to continue your conversations.'}</Text>

        {reg ? <Field label="Name" value={name} onChangeText={setName} autoCapitalize="words" autoComplete="name" /> : null}
        <Field label="Email" value={email} onChangeText={setEmail} keyboardType="email-address" autoComplete="email" />
        <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry autoComplete={reg ? 'new-password' : 'current-password'} />
        {reg ? (
          <>
            <Field label="Age" value={age} onChangeText={(t) => setAge(t.replace(/[^0-9]/g, ''))} keyboardType="number-pad" maxLength={3} />
            <Text style={s.label}>Gender</Text>
            <View style={s.chips}>{GENDERS.map((g) => <Chip key={g.value} label={g.label} selected={gender === g.value} onPress={() => setGender(g.value)} />)}</View>
          </>
        ) : null}

        {error ? <View style={s.err} accessibilityRole="alert"><Text style={s.errText}>{error}</Text></View> : null}
        <Button label={reg ? 'Create account' : 'Sign in'} onPress={submit} busy={busy} style={{ marginTop: 6 }} />
        <Button label={reg ? 'I already have an account' : 'Create an account'} tone="ghost" onPress={() => { setMode(reg ? 'login' : 'register'); setError(''); }} style={{ marginTop: 10 }} />
        <Text style={s.fine}>General health information, not a diagnosis. In an emergency call 112 or your local number.</Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const s = StyleSheet.create({
  brand: { flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 26 },
  mark: { width: 36, height: 36, borderRadius: 10, backgroundColor: C.tide, alignItems: 'center', justifyContent: 'center' },
  brandText: { fontSize: 22, fontWeight: '800', color: C.ink },
  h1: { fontSize: 30, fontWeight: '800', color: C.ink, letterSpacing: -0.5 },
  sub: { fontSize: 15.5, lineHeight: 22, color: C.ink500, marginTop: 6, marginBottom: 22 },
  label: { fontSize: 13.5, fontWeight: '600', color: C.ink600, marginBottom: 8 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 16 },
  err: { backgroundColor: C.signal50, borderWidth: 1, borderColor: 'rgba(194,59,46,0.3)', borderRadius: 10, padding: 12, marginBottom: 10 },
  errText: { color: C.signal700, fontSize: 14.5, lineHeight: 20 },
  fine: { marginTop: 22, fontSize: 12.5, lineHeight: 18, color: C.ink400, textAlign: 'center' },
});
