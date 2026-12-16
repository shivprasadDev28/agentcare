export interface User { id: number; name: string; email: string; age: number; gender: string }
export interface Chat { id: number; title: string; created_at: string; updated_at: string; last_message?: string }
export interface Pending { symptom: string }
export interface Message {
  id: number; chat_id?: number; role: 'user' | 'assistant'; kind: string; content: string;
  payload: any | null; created_at?: string;
}
export interface TopItem {
  disease: string; prob: number; category?: string;
  evidence?: { symptom: string; rate: number; lift: number }[];
  typical_not_reported?: { symptom: string; rate: number }[];
}
export interface ResultPayload {
  top: TopItem[]; confidence_label: 'low' | 'moderate' | 'high'; models_agreeing: number; n_models: number;
  model_votes?: { model: string; top: string; prob: number }[];
  summary: string; sections?: { title: string; text: string; source: string }[]; curated_card?: boolean;
  alerts?: { level: string; title: string; advice: string }[]; disclaimer: string; questions_asked: number;
  sources?: { id: string; title: string }[]; trace?: { step: string; label: string; ms: number }[];
  llm?: { used: boolean; model: string | null; verification?: { kept: number; sentences_in: number } | null };
}
export interface StatusEvent { step: string; label: string; phase: 'start' | 'done'; ms?: number }
export type AnswerValue = 'yes' | 'no' | 'unsure';
