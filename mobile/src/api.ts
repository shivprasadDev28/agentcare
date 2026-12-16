import * as SecureStore from 'expo-secure-store';
import { fetch as streamFetch } from 'expo/fetch';
import { API_BASE } from './config';
import type { AnswerValue, Chat, Message, Pending, StatusEvent, User } from './types';

const TOKEN_KEY = 'agentcare_token';
let token: string | null = null;

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function loadToken(): Promise<string | null> {
  try { token = await SecureStore.getItemAsync(TOKEN_KEY); } catch { token = null; }
  return token;
}
async function saveToken(t: string | null): Promise<void> {
  token = t;
  try {
    if (t) await SecureStore.setItemAsync(TOKEN_KEY, t);
    else await SecureStore.deleteItemAsync(TOKEN_KEY);
  } catch { /* keep the in-memory token */ }
}

const NETWORK_MSG =
  `Cannot reach the AgentCare server at ${API_BASE}. Is the backend running, and did you run "adb reverse tcp:8000 tcp:8000"?`;

function headers(json = true): Record<string, string> {
  const h: Record<string, string> = { Accept: 'application/json' };
  if (json) h['Content-Type'] = 'application/json';
  if (token) h.Authorization = `Bearer ${token}`;
  return h;
}

function detail(data: any, status: number): string {
  const d = data && data.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d) && d[0] && d[0].msg) return String(d[0].msg);
  return `Request failed (${status})`;
}

async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API_BASE + path, {
      method, headers: headers(body !== undefined), credentials: 'omit',
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, NETWORK_MSG);
  }
  let data: any = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) throw new ApiError(res.status, detail(data, res.status));
  return data as T;
}

// ------------------------------------------------------------------- auth
export async function login(email: string, password: string): Promise<User> {
  const d = await request<{ user: User; token: string }>('/api/auth/login', 'POST', { email, password });
  await saveToken(d.token);
  return d.user;
}
export const register = (b: { name: string; email: string; password: string; age: number; gender: string }) =>
  request<{ id: number }>('/api/auth/register', 'POST', b);
export async function me(): Promise<User> { return (await request<{ user: User }>('/api/auth/me')).user; }
export async function logout(): Promise<void> {
  try { await request('/api/auth/logout', 'POST'); } catch { /* sign out locally anyway */ }
  await saveToken(null);
}
export const hasToken = () => token !== null;
export async function health(): Promise<{ llm: { ok: boolean; model: string; detail?: string } }> { return request('/api/health'); }

// ------------------------------------------------------------------ chats
export async function listChats(): Promise<Chat[]> { return (await request<{ chats: Chat[] }>('/api/chats')).chats; }
export async function createChat(): Promise<Chat> { return (await request<{ chat: Chat }>('/api/chats', 'POST', {})).chat; }
export const renameChat = (id: number, title: string) => request(`/api/chats/${id}`, 'PATCH', { title });
export const deleteChat = (id: number) => request(`/api/chats/${id}`, 'DELETE');
export async function getChat(id: number): Promise<{ chat: { id: number; title: string; pending: Pending | null; busy: boolean }; messages: Message[] }> {
  return request(`/api/chats/${id}`);
}
export const sendFeedback = (messageId: number, rating: 1 | -1) =>
  request(`/api/messages/${messageId}/feedback`, 'POST', { rating });

// ------------------------------------------------------- message streaming
export type MessageBody = { text: string; answer?: { symptom: string; value: AnswerValue } };
export interface FinalMessage { message: Message; chat: { id: number; title: string; pending: Pending | null } }
export interface StreamHandlers { onStatus?: (s: StatusEvent) => void; onToken?: (t: string) => void }

/** Incremental UTF-8 decoder (Hermes may not ship TextDecoder). */
class Utf8Stream {
  private tail: number[] = [];
  push(chunk: Uint8Array): string {
    const bytes = this.tail.concat(Array.from(chunk));
    let end = bytes.length;
    // hold back an incomplete multi-byte sequence at the end
    for (let back = 1; back <= Math.min(3, bytes.length); back++) {
      const b = bytes[bytes.length - back];
      if ((b & 0xc0) === 0x80) continue;           // continuation byte: keep looking for the lead byte
      const need = b >= 0xf0 ? 4 : b >= 0xe0 ? 3 : b >= 0xc0 ? 2 : 1;
      if (need > back) end = bytes.length - back;
      break;
    }
    this.tail = bytes.slice(end);
    return decodeUtf8(bytes.slice(0, end));
  }
}
function decodeUtf8(b: number[]): string {
  let out = '';
  for (let i = 0; i < b.length;) {
    const c = b[i++];
    if (c < 0x80) out += String.fromCharCode(c);
    else if (c < 0xe0) out += String.fromCharCode(((c & 0x1f) << 6) | (b[i++] & 0x3f));
    else if (c < 0xf0) { out += String.fromCharCode(((c & 0x0f) << 12) | ((b[i++] & 0x3f) << 6) | (b[i++] & 0x3f)); }
    else {
      const cp = ((c & 0x07) << 18) | ((b[i++] & 0x3f) << 12) | ((b[i++] & 0x3f) << 6) | (b[i++] & 0x3f);
      const x = cp - 0x10000;
      out += String.fromCharCode(0xd800 + (x >> 10), 0xdc00 + (x & 0x3ff));
    }
  }
  return out;
}

/** Splits an SSE buffer into events; returns the unconsumed rest. */
function drain(buf: string, on: (ev: string, data: any) => void): string {
  let i: number;
  while ((i = buf.indexOf('\n\n')) >= 0) {
    const block = buf.slice(0, i);
    buf = buf.slice(i + 2);
    let ev = 'message', data = '';
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) ev = line.slice(6).trim();
      else if (line.startsWith('data:')) data += line.slice(5).trim();
    }
    if (data) { try { on(ev, JSON.parse(data)); } catch { /* ignore malformed event */ } }
  }
  return buf;
}

/**
 * Sends a message and streams agent progress. Resolves with the final assistant message,
 * or null when the connection ended early (the caller should then poll the chat).
 */
export async function sendMessage(chatId: number, body: MessageBody, h: StreamHandlers = {}): Promise<FinalMessage | null> {
  let res: Awaited<ReturnType<typeof streamFetch>>;
  try {
    res = await streamFetch(`${API_BASE}/api/chats/${chatId}/messages?stream=1`, {
      method: 'POST', headers: { ...headers(), Accept: 'text/event-stream' }, body: JSON.stringify(body), credentials: 'omit',
    });
  } catch {
    throw new ApiError(0, NETWORK_MSG);
  }
  if (!res.ok) {
    let data: any = null;
    try { data = await res.json(); } catch { /* ignore */ }
    throw new ApiError(res.status, detail(data, res.status));
  }
  let final: FinalMessage | null = null;
  const on = (ev: string, d: any) => {
    if (ev === 'status') h.onStatus?.(d as StatusEvent);
    else if (ev === 'token') h.onToken?.(d.text as string);
    else if (ev === 'message') final = d as FinalMessage;
  };
  const reader = res.body && typeof (res.body as any).getReader === 'function' ? (res.body as any).getReader() : null;
  try {
    if (reader) {
      const dec = new Utf8Stream();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf = drain(buf + dec.push(value as Uint8Array), on);
      }
    } else {
      // streaming body not available on this runtime: the server still ran the turn, so just read it all
      drain(await res.text(), on);
    }
  } catch {
    /* connection dropped mid-stream: the server finishes the turn anyway; caller will recover */
  }
  return final;
}
