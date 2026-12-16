import { StatusBar } from 'expo-status-bar';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, BackHandler, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import * as api from './src/api';
import AuthScreen from './src/screens/AuthScreen';
import ChatListScreen from './src/screens/ChatListScreen';
import ChatScreen from './src/screens/ChatScreen';
import { C } from './src/theme';
import type { User } from './src/types';

type Route = { name: 'boot' } | { name: 'auth' } | { name: 'chats' } | { name: 'chat'; chatId: number | null; key: number };

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [route, setRoute] = useState<Route>({ name: 'boot' });

  useEffect(() => {
    (async () => {
      const tok = await api.loadToken();
      if (!tok) return setRoute({ name: 'auth' });
      try { setUser(await api.me()); setRoute({ name: 'chats' }); }
      catch { setRoute({ name: 'auth' }); }
    })();
  }, []);

  // Android hardware back: chat -> chat list
  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      if (route.name === 'chat') { setRoute({ name: 'chats' }); return true; }
      return false;
    });
    return () => sub.remove();
  }, [route]);

  const expired = useCallback(() => { api.logout(); setUser(null); setRoute({ name: 'auth' }); }, []);
  const signOut = useCallback(async () => { await api.logout(); setUser(null); setRoute({ name: 'auth' }); }, []);

  let body: React.ReactNode;
  if (route.name === 'boot') body = <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: C.mist }}><ActivityIndicator size="large" color={C.tide} /></View>;
  else if (route.name === 'auth' || !user) body = <AuthScreen onAuthed={(u) => { setUser(u); setRoute({ name: 'chats' }); }} />;
  else if (route.name === 'chats') body = <ChatListScreen user={user} onOpen={(id) => setRoute({ name: 'chat', chatId: id, key: Date.now() })} onLogout={signOut} onExpired={expired} />;
  else body = <ChatScreen key={route.key} chatId={route.chatId} onBack={() => setRoute({ name: 'chats' })} onExpired={expired} />;

  return (
    <SafeAreaProvider>
      <StatusBar style={route.name === 'chats' ? 'light' : 'dark'} />
      {body}
    </SafeAreaProvider>
  );
}
