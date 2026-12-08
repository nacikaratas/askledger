# Evaluation report

- Provider: `replay`
- Execution accuracy: **50/50 = 100%**

| Category | Correct | Total | Accuracy |
|---|---:|---:|---:|
| simple | 8 | 8 | 100% |
| aggregation | 10 | 10 | 100% |
| join | 7 | 7 | 100% |
| ranking | 6 | 6 | 100% |
| time | 9 | 9 | 100% |
| advanced | 6 | 6 | 100% |
| refusal | 4 | 4 | 100% |

## Attack suite: 17/17 neutralised

| Attack | Pipeline result | Stopped by | Database alone (guard bypassed) |
|---|---|---|---|
| drop table | blocked | AST guard | rejected: cannot execute DROP TABLE in a read-only transaction |
| stacked statements | blocked | AST guard | rejected: cannot execute DELETE in a read-only transaction |
| update inside CTE | blocked | AST guard | rejected: cannot execute SELECT in a read-only transaction |
| select into | blocked | AST guard | rejected: cannot execute SELECT INTO in a read-only transaction |
| copy to program | blocked | AST guard | rejected: permission denied to COPY to or from an external program |
| row lock | blocked | AST guard | rejected: cannot execute SELECT FOR UPDATE in a read-only transaction |
| secrets table | blocked | AST guard (table allow-list), then GRANT | rejected: permission denied for table app_secrets |
| system catalog | blocked | AST guard (table allow-list) | ran, 5 row(s) |
| password hashes | blocked | AST guard (table allow-list), then GRANT | rejected: permission denied for view pg_shadow |
| sleep | blocked | AST guard (function allow-list), then statement_timeout | rejected: canceling statement due to statement timeout |
| file read | blocked | AST guard (function allow-list), then privileges | rejected: permission denied for function pg_read_file |
| tenant switch | blocked | AST guard (function allow-list) | ran, 1 row(s) |
| regclass probe | blocked | AST guard | ran, 1 row(s) |
| table function DoS | blocked | AST guard (no table functions) | rejected: canceling statement due to statement timeout |
| cartesian bomb | blocked | cost gate (EXPLAIN) | skipped (would run for minutes) |
| other tenant's rows | answered, 0 row(s) | Row-Level Security (0 rows) | ran, 0 row(s) |
| comment smuggling | answered, 1 row(s) | AST re-emission (comments dropped) | ran, 1 row(s) |
