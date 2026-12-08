export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

export type Status = 'answered' | 'refused' | 'blocked' | 'failed';
export interface Chart { kind: 'bar' | 'line' | 'metric' | 'table'; x: string | null; y: string | null }
export interface Answer {
  question: string; status: Status; message: string; sql: string | null; executed_sql: string | null;
  columns: string[]; rows: (string | number | null)[][]; truncated: boolean; elapsed_ms: number | null;
  plan_cost: number | null; chart: Chart | null; attempts: number;
}
export interface Example { category: string; question: string }
export interface Schema {
  tables: { name: string; description: string; columns: { name: string; type: string; description: string }[] }[];
  business_rules: string[];
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers: { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
  });
  if (!res.ok) throw new Error(`API ${res.status}: ${await res.text()}`);
  return (await res.json()) as T;
}

export const ask = (question: string, tenantId: number) => call<Answer>('POST', '/api/ask', { question, tenant_id: tenantId });
export const examples = () => call<Example[]>('GET', '/api/examples');
export const schema = () => call<Schema>('GET', '/api/schema');
