# ADR 0002: Provider-independent pipeline, schema catalog, and an execution-accuracy evaluation

- Status: accepted (2026-12-08)

## Context

Text-to-SQL quality is easy to claim and hard to measure; the README must not claim a number we did not obtain.
We also have no paid API budget and the demo must run with no key.

## Decision

1. **Ports and adapters.** `LLM` and `QueryExecutor` are `Protocol`s in `application/ports.py`. The pipeline
   (`AskLedger`) knows neither OpenAI nor psycopg. Adapters: `OpenAICompatibleLLM` (Gemini, Groq and Ollama all expose
   the chat-completions protocol, only `LLM_BASE_URL` changes) and `ReplayLLM` (offline).
2. **One catalog, two consumers.** `domain/catalog.py` describes tables, columns and business rules once. It renders
   the schema section of the prompt *and* is the guard's table allow-list. An integration test fails if the catalog
   drifts from `information_schema`. The model is never told about `tenant_id`; RLS supplies it.
3. **Few-shot + explicit business rules.** "Revenue means paid orders" is stated as a rule in the prompt, because
   the most common text-to-SQL failure is a plausible query with the wrong business definition.
4. **One repair round** for database errors (wrong column, bad cast), feeding the error back. Guard rejections are
   *not* retried: asking a model to try again after a security refusal is how you teach it to probe.
5. **Evaluation = execution accuracy.** 50 questions, each with a hand-written gold query. A model answer is correct
   when its result set equals the gold result set (order matters only for ranked questions; decimals compare at cents).
   Four questions are unanswerable by design and score when the pipeline refuses. Seed data is deterministic so gold
   answers never drift.

## What the number means (and does not)

The committed report shows 50/50 with provider `replay`. `ReplayLLM` returns the gold SQL, so this is a **harness
check**: gold queries pass the guard, pass the cost gate, run under RLS, and the scorer accepts them. It says nothing about
any model. Running `python -m askledger eval --provider openai` with a key gives the real number; we did not have
a key when this was built, so none is claimed.

Because a harness check can pass for the wrong reason, three guards exist: the scorer is unit-tested to reject wrong
answers and different row counts, `test_no_gold_answer_is_vacuous` rejects gold queries that return only NULLs
(an earlier seed bug made the eval trivially "pass" on NULL = NULL), and refusal questions only score on an actual refusal.

## Consequences

Swapping or A/B-ing providers is a config change plus one `eval` run. Adding a question is one line in
`evaluation/dataset.py`, and CI immediately checks that its gold query is guard-clean and non-vacuous.
