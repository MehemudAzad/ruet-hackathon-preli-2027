# Night Watch: real-time rule engine (Byte City AI Hackathon, Mission 01)

An HTTP service that receives every event of a simulated banking night and returns the single correct
decision for each one. It runs the bank's fraud rules, which arrive as spoken English.

* `GET /health` returns `{"status":"ok"}`
* `POST /decide` takes one event and returns one decision (Problem Statement §5, §7, §8)

## Status

| Part | State |
|---|---|
| Validation and error codes (400 / 409) | done, tested |
| Per-night state, isolation, several nights at once | done, tested |
| Ordering: out-of-order delivery, duplicates, gap timeout, STALE_SEQ, PAYLOAD_MISMATCH | done, tested |
| Balances, holds, hold capacity per Dhaka hour, freezes, analyst verdicts, INTERNAL credits | done, tested |
| All built-in facts and all 49 features of the keyword table | done, checked one by one against the spec |
| Rule evaluator (operators, missing values, strict types, NFC + case folding) | done, tested |
| English → rule, step 1: **rule-based parser, no AI** (`app/compiler/rulebased.py`) | 255/255 known-answer texts, 1474/1474 reworded variants, 1390 meaning-changing mutations with 0 wrong |
| English → rule, step 2: LLM fallback for the texts the parser refuses | 21/21 corpus via OpenRouter `deepseek/deepseek-v4.1-flash-1017`; used only if `OPENAI_API_KEY` is set |
| Night 0 replay | 40/40 checks, also with 40 nights at once, shuffled, with duplicates |
| Robustness (`stress/robustness.py`) | 0 failures: lost events, races, 2000 corrupted events, raw HTTP abuse, 3000 sessions |

## Tech stack, AI tools and credits

*(Required by the rulebook, §3.1 and §4.1.)*

* **Language and runtime:** Python 3.12, one asyncio process; all state in memory (no database).
* **Libraries (open source):**
  * [Starlette](https://www.starlette.io/) (BSD-3): HTTP framework.
  * [uvicorn](https://www.uvicorn.org/) (BSD-3): server.
  * [httpx](https://www.python-httpx.org/) (BSD-3): calls to the LLM API.
  * [pytest](https://pytest.org/) (MIT): tests.
* **AI in the running service:** English rule texts are translated first by a hand-written, rule-based parser
  (`app/compiler/rulebased.py`, no AI). Only a text the parser refuses goes to **DeepSeek V4.1 Flash**
  (`deepseek/deepseek-v4.1-flash-1017`) through **OpenRouter**, an OpenAI-compatible chat API, and only when
  `OPENAI_API_KEY` is set. The LLM translates the *condition* only. Code reads the outcome words, checks the
  LLM's output, and does everything else: ordering, balances, features, decisions.
* **AI coding assistant:** **Claude Code** (Anthropic), used by the team to write code, tests, test corpora and
  documentation. Every team member reviewed and can explain the code.
* **Contest material:** the worked examples in `app/compiler/prompt.py` and the translations in
  `rule_cache.seed.json` are the practice-night (Night 0) rules and the compiled forms given in the organisers'
  *Night Watch Rule Language* document §1.7. Hidden nights use other rule texts, so these only serve as examples
  and test fixtures.
* **Deployed commit:** the hash given in the submission form.

## Run locally

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
# optional LLM fallback: settings in night-watch/.env (gitignored) or real environment variables:
#   OPENAI_BASE_URL=https://openrouter.ai/api/v1  OPENAI_MODEL=deepseek/deepseek-v4.1-flash-1017  OPENAI_API_KEY=sk-or-...
# without a key, the rule-based parser translates everything it can; texts it refuses never match
.venv/bin/python -m uvicorn app.main:app --port 8000 --workers 1
```

Deploy with the `Dockerfile` or `Procfile`: **one** instance, **one** worker (all state is in memory), always on.

## Test

```bash
.venv/bin/python -m pytest -q tests stress/test_engine_stress.py stress/test_parser_guards.py   # 416 tests
python3 -I scripts/replay_night.py ../problems/Night_Watch_Night_0.json --url http://127.0.0.1:8000 -v
.venv/bin/python stress/robustness.py --url http://127.0.0.1:8000      # black-box attack on a running server
.venv/bin/python stress/paraphrase_fuzz.py                             # parser: meaning-preserving rewordings
.venv/bin/python stress/audit/mutate.py                                # parser: meaning-changing mutations
.venv/bin/python stress/audit/probes.py                                # parser: targeted probes
.venv/bin/python stress/probe.py "If the amount is ..."                # what one text compiles to
OPENAI_API_KEY=sk-... .venv/bin/python scripts/compile_check.py --repeat 3   # LLM translation accuracy
```

Test reports: `stress/PARSER_REVIEW.md`, `stress/AUDIT_BUGS.md`, `stress/COMPILER_BUGS.md` (parser audits), `LLM_TEST_REPORT.md` (LLM runs),
`stress/FINDINGS.md` (engine stress tests).

## How it works

```
app/main.py          HTTP, JSON parsing, validation, session lookup
app/validation.py    400 codes: MALFORMED_JSON, MISSING_FIELD, INVALID_FIELD, UNKNOWN_TYPE/SESSION/ACCOUNT
app/session.py       one night: sequencer (pending buffer + gap timer), ledger, decision pipeline §10.2
app/rules.py         condition evaluation, combining matched rules into one decision
app/facts.py         event.* / built-in facts
app/features.py      every f.* feature, written out exactly from the keyword table
app/compiler/        English -> rule: rulebased.py (parser), compile.py (guards, cache, LLM fallback), prompt.py
rule_cache.seed.json verified translations (exact text -> rule), loaded at start-up
```

* **Ordering.** Events of a night are processed strictly in `seq` order, one at a time, inside a single asyncio
  process. That makes rushes on one account safe without locks. An event that arrives early waits, with its
  HTTP request held open. A missing seq is given up `gap_timeout_ms` after the first later event arrived, so
  all the gaps of one wave expire together (never one after another), even while an earlier event still waits
  for its rules. A late copy of a given-up seq gets `409 STALE_SEQ`.
* **Rules compile in the background.** `SESSION_START` and `RULES_UPDATE` are answered with ACK immediately,
  and compiling starts the moment the event arrives. Only a money event that reaches the rule engine waits for
  the compile, at most 4 s from its own arrival (`RULE_WAIT_S`). After that it is decided with the parser's
  rules alone, and a rule still at the LLM takes effect from the next event once its answer arrives. Measured:
  4.0 s with the LLM unreachable, under the 8 s limit. Rules compile in parallel, and results are cached by
  exact text.
* **The parser never waits for a dead LLM.** After 3 LLM failures or timeouts in a row the LLM is skipped for
  30 s, then tried again (`LLM_BREAKER_FAILS`, `LLM_BREAKER_PAUSE_S`). While it is skipped, a text the parser
  refuses gets the fallback at once, so later nights answer instantly instead of waiting 4 s each.
* **English → rule.** Order for each text: exact-text cache, then the rule-based parser, then the LLM (only if
  `OPENAI_API_KEY` is set), then the never-match fallback.
  * The outcome (decision, reason, freeze, stop) comes from the fixed outcome words (`parse_outcome`).
  * The lexer masks quoted values, the comparison phrases ("X or more", "at least", "is not equal to", "is one
    of these:"…), lists of event kinds, "counting this one" and the list headers. Then "both/and",
    "either/or", "all of these:" and "it is not the case that" are parsed as an explicit tree.
  * A clause that describes history is turned into a *signature*: aggregation, event types, key, window,
    counting this one or not, and filter. The signature is matched against `app/features.py` `FEATURES`, so a
    window or combination the table doesn't define becomes an undefined (missing) fact automatically.
  * **Guards (`compile.py`): refuse rather than guess.** A parse is refused, and handed to the LLM, when the
    text has a negation the parser does not handle, a comparison word outside the §1.7 set ("greater than",
    "between"…), "unless", or when a compiled value cannot fit its fact's type (e.g. a number against a yes/no
    fact). Age bands said as numbers ("aged at least 60") are mapped to the band values. A lint step checks that
    every number and quoted value of the text is in the rule.

## Judgement calls and organizer clarifications

* **Several matched rules** (`app/rules.py`), as clarified by the organizers on 10 Dec: the strictest decision
  wins (DECLINE > HOLD > APPROVE); reason codes come only from the matched rules whose decision is the winning one,
  in evaluation order, de-duplicated, with NONE left out when there are other codes.
* **Compile failure → never 422** (`app/session.py`). A rule that fails to compile keeps its previous
  translation (same id), or otherwise never matches, and keeps retrying in the background. The answer is still
  ACK, because 422 is never the expected answer.
* **Duplicates**, as clarified by the organizers: the same session_id, seq and payload, except that `received_at`
  may differ; any other difference gives `PAYLOAD_MISMATCH`.
* **Unlisted fields** ("may appear on any event. Ignore them.") are dropped before anything reads the event, so a
  stray `amount` on a LOGIN never reaches a feature.
* **Validation extras.** These return `INVALID_FIELD`: negative day counts, `received_at` earlier than `ts`,
  an empty `session_id`, and `seq` < 1.
* **`event.*` paths** outside the keyword table (e.g. `event.ts`, `event.seq`) count as missing.
* **Paths.** `/decide/` and `//decide` are served as `/decide`, in case the base URL is used with a trailing slash.
