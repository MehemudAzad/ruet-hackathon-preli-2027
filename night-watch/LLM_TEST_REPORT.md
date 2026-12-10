# LLM rule-translation: test report

*10 Dec 2026, runs between 19:20 and 20:10. Every number below was measured on a laptop, calling the API over
the internet.*

## Summary

* **Zero mistranslations.** Every rule the LLM returned had the right meaning, in every run, including an
  injection-style rule. Every failure we saw was API-side: `402 Payment Required` from a low balance, plus 4
  errors in run 3 whose type wasn't logged then (most likely timeouts). The service recovered from them by retrying.
* **Fast enough.** One rule compiles in a median of **about 1.8–2.4 s**, with 90% under **2.9 s**. After the
  fixes below, Night 0's rule update is compiled and applied in **1.3–2.1 s**. The grader allows 8 s.
* **Night 0 with live compiling:** **40/40 checks** on every cold run after the fixes (5 of 5).
* **⚠️ Credit is the main risk.** **$0.11 left.** With a low balance, OpenRouter refuses requests that run at the
  same time: 11 of 21 first attempts got `402` in the concurrency test. **Top up about $5** before the evaluation.

## Setup

| Item | Value |
|---|---|
| Provider | OpenRouter (OpenAI-compatible chat API) |
| Model | `deepseek/deepseek-v4.1-flash-1017` |
| Request | temperature 0, `seed` 7, JSON output mode, answer capped at 1000 tokens, routed to the fastest provider (`provider.sort = latency`) |
| Prompt | system prompt (keyword table + wording conventions) + 7 worked examples + the rule text |

### What one "compile" is

1. Quoted values in the rule text are replaced by placeholders, so the LLM never sees them.
2. The LLM returns the condition as JSON.
3. Code reads the decision, reason, freeze and stop from the fixed outcome words.
4. The output is checked:
   * the structure and operators are valid;
   * every fact is a keyword (or marked undefined);
   * every number and quoted value in the text appears in the rule.

   On a problem, the LLM gets one retry with the problem explained.
5. The result is cached by exact text.

A compile time below includes all of that, retries included.

## Test sets

**Translation corpus** (`tests/rule_corpus.py`): 21 rule texts, worded the way the desk speaks, each with its
expected rule. They cover:

| Area | Cases |
|---|---|
| Night 0 texts (exact) | 3 |
| Mule activity (payee senders counting / not counting this one, MFS agents, largest cash-out) | 3 |
| Card testing (small payments, foreign online, empty list) | 3 |
| Social engineering (elderly / 60+, Bangla memo words, beneficiary just added) | 2 |
| Dormant reactivation (last active, % of monthly average, away from home) | 1 |
| `not`, missing values, typed values (`"7000"`, the number 1) | 3 |
| Undefined things (unlisted window, risk score) | 2 |
| Prompt injection inside quoted values | 1 |
| Device change + reset method, shared device, Dhaka hour + outgoing sum | 3 |

Comparison is **by meaning**: order inside all/any is ignored and nested groups are flattened.

**Night 0** (`problems/Night_Watch_Night_0.json`): the practice night, replayed against a running server with an
empty rule cache, so its rules are compiled live through the LLM. Seq 6 (a transfer) arrives right after the rule
update at seq 5, so **its response time is effectively the time to compile and apply the new ruleset**.

## All runs, in order

| # | Run | Result | Time |
|---|---|---|---|
| 1 | Single rule, first call | correct | 3.6 s (includes opening the connection) |
| 2 | Corpus, 20 rules one at a time (new connection per rule) | **20/20** | median 2.2 s, max 6.0 s |
| 3 | Corpus ×3 = 60 compiles (backup request after 2.5 s; shared connection) | **56/60**: 4 failures in a row (#53–56), API errors with an empty message (most likely timeouts), no wrong translations; one of those texts compiled fine moments later | median 1.8 s, 90% ≤ 2.9 s, max 9.1 s |
| 4 | Night 0 live, 3 replays on one server | run 1: **38/40** (one rule hit `402`, two facts came back null; recovered by background retry 3 s later); runs 2–3: **40/40** | transfer: 3.3 s, 1.4 s, cached |
| 5 | Corpus after capping the answer at 1000 tokens | **20/20**, no `402` | max 4.3 s |
| 6 | Night 0 cold ×3 (fresh server each time) | **40/40** ×3 | transfer: **7.3 s** (see note), 3.8 s, 1.7 s |
| 7 | Night 0 cold ×4, after: fastest-provider routing, connections kept open, 6 s wait limit | **40/40** ×4, 0 warnings | transfer: 1.8, 2.1, 1.8, 1.7 s |
| 8 | Corpus after injection hardening (21 rules, incl. injection case) | **21/21** | max 1.7 s |
| 9 | Night 0 cold ×1 after hardening | **40/40**, 0 warnings | transfer: 1.3 s |
| 10 | **21 rules compiled at the same time** | **21/21**; 11 of 21 first attempts got `402`, all succeeded on retry | wall clock 3.6 s; per rule median 2.4 s, max 3.6 s |

Note on run 6: the first cold run hit the 7.3 s wait limit then in force. The transfer was answered with the
rule's previous translation (same rule id), which happened to be correct. That was too close to the grader's 8 s,
and it led to the fixes in run 7.

## Problems found and what we changed

| Problem | Evidence | Fix | Verified by |
|---|---|---|---|
| A low balance makes OpenRouter refuse requests (`402`) | runs 4, 10 | answer cap of 1000 tokens (OpenRouter reserves the worst-case cost per request); **top-up still needed** | run 5 (no 402 one at a time); run 10 still shows 402s when 21 run at once |
| A rule that failed once stayed broken for the whole night | run 4 | background retry with backoff; the rule is used as soon as it compiles | run 4 recovered in 3 s; unit test |
| Slow outliers (6–9 s) and failed requests | runs 2, 3, 6 | backup request after 2.5 s; fastest-provider routing; connections kept open (were closed after 5 s idle) | runs 7–9: 1.3–2.1 s |
| Waiting up to 7.3 s risks the 8 s timeout | run 6 | a money event waits at most 6 s, then uses what is ready (previous translation) | run 7 |
| Prompt injection via quoted values | review | quoted values never reach the LLM (placeholders, restored exactly); rule text marked as data; texts over 3000 chars refused | run 8, injection case 21/21; unit test |
| Empty error messages in logs | run 3 | errors now logged with their type | run 4 onward |

## How compile time fits the 8 s limit

* `SESSION_START` / `RULES_UPDATE` are answered **at once**. Compiling starts in the background the moment the
  ruleset arrives, with each rule compiled in parallel.
* Only a money event that reaches the rule engine waits for the compile, **at most 6 s** from its own arrival. A
  rule not ready by then uses its previous translation for that event. It is retried in the background and used
  as soon as it compiles.
* Identical rule texts are compiled once and cached.

| Setting | Value | Meaning |
|---|---|---|
| `COMPILE_BUDGET_S` | 7.0 | compile budget from the ruleset's arrival |
| `RULE_WAIT_S` | 6.0 | longest a money event waits for rules |
| `LLM_TIMEOUT_S` | 6.0 | limit per LLM request |
| `HEDGE_AFTER_S` | 2.5 | send a backup request if no answer by then |
| `LLM_MAX_TOKENS` | 1000 | answer cap |
| `LATE_RETRIES` | 8 | background retries for a rule that missed its budget |
| `MAX_RULE_TEXT_CHARS` | 3000 | longer texts are refused without an LLM call |

## Cost

* Everything tonight cost **about $0.05** for roughly 190 LLM requests (retries and backups included), so about
  **$0.0003 per rule compile**.
* The account has **$0.11 left** ($9.89 of $10 used).
* The number of hidden nights is unknown. Even a few thousand compiles cost about $1, so **a $5 top-up covers the
  evaluation**, and it also stops the `402`s that a low balance causes when requests run at the same time.

## What these tests do not show

* **New wording.** Hidden nights use different wording and rules. 21/21 on our corpus is necessary, not
  sufficient. The corpus and its expected answers were written by one person and still need a teammate's
  review, plus more phrasings (see `PARSER_TESTING.md`).
* **Small sample.** About 190 requests on one evening. Provider speed between 10 and 14 Dec may differ.
* **Concurrency beyond 21** simultaneous compiles, and OpenRouter rate limits at that level, are untested.
* **Determinism.** Answers were identical in meaning across 3 repeats, but temperature 0 doesn't guarantee it.
  Caching makes each text compile once per server run.
* **Other providers and models,** including OpenAI directly, were not tested.

## Reproduce

```bash
cd night-watch
.venv/bin/python scripts/compile_check.py --repeat 3          # corpus accuracy + per-rule times
.venv/bin/python scripts/compile_check.py --text "If ..."     # one rule
# Night 0 with live compiling (empty cache):
RULE_SEED_PATH=/nonexistent.json RULE_CACHE_PATH=/tmp/nw_cache.json \
  .venv/bin/python -m uvicorn app.main:app --port 8000 --workers 1
python3 -I scripts/replay_night.py ../problems/Night_Watch_Night_0.json --url http://127.0.0.1:8000
```

## Actions

1. 🔴 **Top up OpenRouter (about $5)** and **set a credit limit on the key**: the URL will be public, and a limit
   caps abuse.
2. 🔴 **Keep the key valid until 14 Dec, 22:00.** Don't rotate it before then.
3. 🟡 Review the corpus answers, add phrasings, and re-run `compile_check.py --repeat 3` after any prompt change.
