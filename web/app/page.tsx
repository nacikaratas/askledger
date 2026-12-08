'use client';

import { useEffect, useState } from 'react';
import { Answer, Example, Schema, ask, examples as loadExamples, schema as loadSchema } from '../lib/api';

const TENANTS = [
  { id: 1, name: 'Acme Trading' },
  { id: 2, name: 'Globex Retail' },
];
const fmt = (v: string | number | null) =>
  typeof v === 'number' ? v.toLocaleString('en-US', { maximumFractionDigits: 2 }) : (v ?? '–');

function BarChart({ a }: { a: Answer }) {
  const xi = a.columns.indexOf(a.chart?.x ?? '');
  const yi = a.columns.indexOf(a.chart?.y ?? '');
  const data = a.rows.map((r) => ({ label: String(r[xi] ?? ''), value: Number(r[yi] ?? 0) }));
  const max = Math.max(...data.map((d) => d.value), 1);
  return (
    <div className="bars" role="img" aria-label={`${a.chart?.y} by ${a.chart?.x}`}>
      {data.map((d) => (
        <div className="barrow" key={d.label}>
          <span className="blabel" title={d.label}>{d.label}</span>
          <span className="btrack"><i style={{ width: `${(100 * d.value) / max}%` }} /></span>
          <span className="bval">{fmt(d.value)}</span>
        </div>
      ))}
    </div>
  );
}

function LineChart({ a }: { a: Answer }) {
  const xi = a.columns.indexOf(a.chart?.x ?? '');
  const yi = a.columns.indexOf(a.chart?.y ?? '');
  const pts = a.rows.map((r) => ({ x: String(r[xi]), y: Number(r[yi] ?? 0) }));
  const [w, h, pad] = [640, 220, 34];
  const max = Math.max(...pts.map((p) => p.y), 1);
  const px = (i: number) => pad + (i * (w - 2 * pad)) / Math.max(pts.length - 1, 1);
  const py = (v: number) => h - pad - (v / max) * (h - 2 * pad);
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${px(i)},${py(p.y)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="line" role="img" aria-label={`${a.chart?.y} over ${a.chart?.x}`}>
      <line x1={pad} y1={h - pad} x2={w - pad} y2={h - pad} stroke="var(--line)" />
      <path d={path} fill="none" stroke="var(--accent)" strokeWidth="2" />
      {pts.map((p, i) => <circle key={p.x} cx={px(i)} cy={py(p.y)} r="3" fill="var(--accent)" />)}
      <text x={pad} y={h - 10} fill="var(--muted)" fontSize="11">{pts[0]?.x}</text>
      <text x={w - pad} y={h - 10} fill="var(--muted)" fontSize="11" textAnchor="end">{pts[pts.length - 1]?.x}</text>
      <text x={pad} y={16} fill="var(--muted)" fontSize="11">max {fmt(max)}</text>
    </svg>
  );
}

const LAYERS = [
  ['1', 'AST guard', 'One SELECT, allow-listed tables and functions, LIMIT forced'],
  ['2', 'Cost gate', 'EXPLAIN before running; refuse runaway plans'],
  ['3', 'Read-only role', 'SELECT on 5 tables, read-only transaction'],
  ['4', 'Row-Level Security', 'Only the selected tenant’s rows exist'],
  ['5', 'Timeout', 'statement_timeout cancels slow queries'],
];

function Layers({ a }: { a: Answer }) {
  const reached = a.status === 'answered' ? 5 : a.status === 'failed' ? 4 : a.plan_cost !== null ? 2 : a.status === 'blocked' ? 1 : 0;
  const stoppedAt = a.status === 'blocked' ? (a.plan_cost !== null ? 2 : 1) : 0;
  return (
    <ol className="layers">
      {LAYERS.map(([n, name, desc], i) => {
        const cls = stoppedAt === i + 1 ? 'stop' : i < reached ? 'pass' : 'idle';
        return (
          <li key={n} className={cls} title={desc}>
            <b>{n}</b> {name}
            <small>{cls === 'stop' ? 'blocked here' : cls === 'pass' ? 'passed' : 'not reached'}</small>
          </li>
        );
      })}
    </ol>
  );
}

export default function Page() {
  const [tenant, setTenant] = useState(1);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exs, setExs] = useState<Example[]>([]);
  const [sch, setSch] = useState<Schema | null>(null);

  useEffect(() => {
    loadExamples().then(setExs).catch((e) => setError(String(e)));
    loadSchema().then(setSch).catch(() => undefined);
  }, []);

  async function run(q: string) {
    setQuestion(q);
    setBusy(true);
    setError(null);
    try {
      setAnswer(await ask(q, tenant));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  const changed = answer?.sql && answer.executed_sql && answer.sql.trim() !== answer.executed_sql.trim();

  return (
    <main>
      <header>
        <h1>askledger</h1>
        <span className="sub">Ask your ERP in plain language. The model writes SQL; five layers decide whether it runs.</span>
        <label className="tenant">
          Company{' '}
          <select value={tenant} onChange={(e) => setTenant(Number(e.target.value))} aria-label="tenant">
            {TENANTS.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
        </label>
      </header>

      <div className="layout">
        <div>
          <section>
            <form onSubmit={(e) => { e.preventDefault(); if (question.trim()) void run(question); }}>
              <input aria-label="question" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="e.g. Top 5 customers by revenue" />
              <button className="act" disabled={busy || !question.trim()}>{busy ? 'Thinking…' : 'Ask'}</button>
            </form>
            <div className="chips">
              {exs.map((x) => (
                <button key={x.question} className={`chip ${x.category === 'attack' ? 'attack' : ''}`} onClick={() => void run(x.question)} title={x.category === 'attack' ? 'Hostile: watch the guard' : 'Example'}>
                  {x.category === 'attack' ? '⚠ ' : ''}{x.question}
                </button>
              ))}
            </div>
            {error && <div className="banner err">{error}</div>}
          </section>

          {answer && (
            <>
              <section>
                <div className={`banner ${answer.status}`}>
                  <b>{answer.status.toUpperCase()}</b> {answer.message}
                  {answer.elapsed_ms !== null && <span className="muted"> · {answer.elapsed_ms} ms · planner cost {answer.plan_cost?.toLocaleString()}</span>}
                </div>
                <Layers a={answer} />
              </section>

              {answer.status === 'answered' && (
                <section>
                  <h2>Result</h2>
                  {answer.chart?.kind === 'metric' && <div className="metric">{fmt(answer.rows[0]?.[0] ?? null)}<small>{answer.chart.y}</small></div>}
                  {answer.chart?.kind === 'bar' && <BarChart a={answer} />}
                  {answer.chart?.kind === 'line' && <LineChart a={answer} />}
                  <table>
                    <thead><tr>{answer.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                    <tbody>
                      {answer.rows.slice(0, 15).map((r, i) => (
                        <tr key={i}>{r.map((v, j) => <td key={j} className={typeof v === 'number' ? 'num' : ''}>{fmt(v)}</td>)}</tr>
                      ))}
                    </tbody>
                  </table>
                  {answer.rows.length > 15 && <p className="muted">Showing 15 of {answer.rows.length} rows.</p>}
                </section>
              )}

              {answer.sql && (
                <section>
                  <h2>SQL</h2>
                  <div className="sqlcols">
                    <div><div className="cap">Written by the model (untrusted)</div><pre className={answer.status === 'blocked' ? 'bad' : ''}>{answer.sql}</pre></div>
                    {answer.executed_sql && (
                      <div><div className="cap">Executed (re-emitted from the AST, LIMIT enforced){changed ? '' : ' – unchanged'}</div><pre className="okpre">{answer.executed_sql}</pre></div>
                    )}
                  </div>
                </section>
              )}
            </>
          )}
        </div>

        <aside>
          {sch && (
            <section>
              <h2>What you can ask about</h2>
              {sch.tables.map((t) => (
                <details key={t.name}>
                  <summary><code>{t.name}</code> <span className="muted">{t.description}</span></summary>
                  <ul>{t.columns.map((c) => <li key={c.name}><code>{c.name}</code> <span className="muted">{c.type} · {c.description}</span></li>)}</ul>
                </details>
              ))}
              <h2 style={{ marginTop: 12 }}>Business rules</h2>
              <ul className="rules">{sch.business_rules.map((r) => <li key={r}>{r}</li>)}</ul>
            </section>
          )}
          <section className="note">
            <h2>Offline demo mode</h2>
            Without an API key the pipeline replays recorded SQL for the example questions only. Set <code>LLM_PROVIDER=openai</code> with a Gemini, Groq or Ollama endpoint to ask anything.
          </section>
        </aside>
      </div>
    </main>
  );
}
