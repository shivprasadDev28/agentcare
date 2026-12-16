import React, { useCallback, useEffect, useState } from 'react';
import { Alert, FlatList, Modal, Pressable, RefreshControl, StyleSheet, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as api from '../api';
import { C, R } from '../theme';
import type { Chat, User } from '../types';
import { Button, Logo } from '../ui';

export default function ChatListScreen({ user, onOpen, onLogout, onExpired }: {
  user: User; onOpen: (id: number | null) => void; onLogout: () => void; onExpired: () => void;
}) {
  const insets = useSafeAreaInsets();
  const [chats, setChats] = useState<Chat[] | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [menu, setMenu] = useState<Chat | null>(null);
  const [renaming, setRenaming] = useState<Chat | null>(null);
  const [newTitle, setNewTitle] = useState('');

  const load = useCallback(async () => {
    try { setChats(await api.listChats()); setError(''); }
    catch (e) {
      if (e instanceof api.ApiError && e.status === 401) return onExpired();
      setError(e instanceof Error ? e.message : 'Could not load your chats.');
      setChats((c) => c ?? []);
    }
  }, [onExpired]);
  useEffect(() => { load(); }, [load]);

  const confirmDelete = (c: Chat) => {
    setMenu(null);
    Alert.alert('Delete this chat?', `"${c.title}" and its messages will be removed permanently.`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Delete', style: 'destructive', onPress: async () => { try { await api.deleteChat(c.id); load(); } catch (e) { Alert.alert('Could not delete', e instanceof Error ? e.message : ''); } } },
    ]);
  };
  const saveRename = async () => {
    if (!renaming || !newTitle.trim()) return;
    try { await api.renameChat(renaming.id, newTitle.trim()); setRenaming(null); load(); }
    catch (e) { Alert.alert('Could not rename', e instanceof Error ? e.message : ''); }
  };

  return (
    <View style={{ flex: 1, backgroundColor: C.mist }}>
      <View style={[s.top, { paddingTop: insets.top + 14 }]}>
        <View style={s.brandRow}>
          <View style={s.mark}><Logo size={20} /></View>
          <Text style={s.brand}>AgentCare</Text>
          <Pressable onPress={() => Alert.alert('Sign out?', 'You can sign in again any time.', [{ text: 'Cancel', style: 'cancel' }, { text: 'Sign out', onPress: onLogout }])} accessibilityRole="button" hitSlop={10}>
            <Text style={s.signout}>Sign out</Text>
          </Pressable>
        </View>
        <Text style={s.hello}>{`Hello, ${user.name.split(' ')[0]}`}</Text>
        <Button label="New chat" onPress={() => onOpen(null)} style={{ marginTop: 14, backgroundColor: C.white }} />
      </View>

      {error ? <View style={s.err}><Text style={s.errText}>{error}</Text></View> : null}
      <FlatList
        data={chats ?? []} keyExtractor={(c) => String(c.id)}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => { setRefreshing(true); await load(); setRefreshing(false); }} tintColor={C.tide} />}
        contentContainerStyle={{ padding: 14, paddingBottom: insets.bottom + 20, gap: 10 }}
        ListEmptyComponent={chats === null ? null : <Text style={s.empty}>No conversations yet. Start a new chat and describe how you feel.</Text>}
        renderItem={({ item }) => (
          <Pressable onPress={() => onOpen(item.id)} onLongPress={() => setMenu(item)} accessibilityRole="button" style={({ pressed }) => [s.item, pressed && { backgroundColor: C.tide50 }]}>
            <View style={{ flex: 1 }}>
              <Text style={s.itemTitle} numberOfLines={1}>{item.title}</Text>
              {item.last_message ? <Text style={s.itemSub} numberOfLines={2}>{item.last_message}</Text> : null}
            </View>
            <Pressable onPress={() => setMenu(item)} accessibilityLabel={`Options for ${item.title}`} hitSlop={10} style={s.dots}><Text style={s.dotsText}>⋯</Text></Pressable>
          </Pressable>
        )}
      />

      <Modal transparent visible={!!menu} animationType="fade" onRequestClose={() => setMenu(null)}>
        <Pressable style={s.backdrop} onPress={() => setMenu(null)}>
          <View style={s.sheet}>
            <Text style={s.sheetTitle} numberOfLines={1}>{menu?.title}</Text>
            <Button label="Rename" tone="ghost" onPress={() => { setRenaming(menu); setNewTitle(menu?.title ?? ''); setMenu(null); }} style={{ marginTop: 10 }} />
            <Button label="Delete" tone="danger" onPress={() => menu && confirmDelete(menu)} style={{ marginTop: 8 }} />
          </View>
        </Pressable>
      </Modal>

      <Modal transparent visible={!!renaming} animationType="fade" onRequestClose={() => setRenaming(null)}>
        <View style={s.backdrop}>
          <View style={s.sheet}>
            <Text style={s.sheetTitle}>Rename chat</Text>
            <TextInput value={newTitle} onChangeText={setNewTitle} maxLength={80} autoFocus style={s.input} onSubmitEditing={saveRename} />
            <View style={{ flexDirection: 'row', gap: 8, marginTop: 12 }}>
              <Button label="Cancel" tone="ghost" onPress={() => setRenaming(null)} style={{ flex: 1 }} />
              <Button label="Save" onPress={saveRename} style={{ flex: 1 }} />
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const s = StyleSheet.create({
  top: { backgroundColor: C.ink, paddingHorizontal: 18, paddingBottom: 18 },
  brandRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  mark: { width: 32, height: 32, borderRadius: 9, backgroundColor: C.tide, alignItems: 'center', justifyContent: 'center' },
  brand: { flex: 1, fontSize: 20, fontWeight: '800', color: C.white },
  signout: { color: C.ink200, fontSize: 14.5, fontWeight: '600' },
  hello: { color: C.white, fontSize: 26, fontWeight: '800', marginTop: 16, letterSpacing: -0.4 },
  item: { flexDirection: 'row', alignItems: 'center', backgroundColor: C.white, borderRadius: R.md, borderWidth: 1, borderColor: C.ink200, padding: 14, gap: 8 },
  itemTitle: { fontSize: 16.5, fontWeight: '700', color: C.ink },
  itemSub: { fontSize: 13.5, lineHeight: 19, color: C.ink400, marginTop: 3 },
  dots: { paddingHorizontal: 6 }, dotsText: { fontSize: 22, color: C.ink400, fontWeight: '800' },
  empty: { textAlign: 'center', color: C.ink400, fontSize: 15, lineHeight: 22, marginTop: 40, paddingHorizontal: 30 },
  err: { margin: 14, marginBottom: 0, backgroundColor: C.signal50, borderRadius: 10, padding: 12 }, errText: { color: C.signal700, fontSize: 14 },
  backdrop: { flex: 1, backgroundColor: 'rgba(15,46,61,0.5)', justifyContent: 'flex-end' },
  sheet: { backgroundColor: C.white, padding: 18, borderTopLeftRadius: 20, borderTopRightRadius: 20, paddingBottom: 28 },
  sheetTitle: { fontSize: 17, fontWeight: '800', color: C.ink },
  input: { marginTop: 12, minHeight: 48, borderWidth: 1.5, borderColor: C.tide, borderRadius: R.sm, paddingHorizontal: 14, fontSize: 16, color: C.ink },
});
