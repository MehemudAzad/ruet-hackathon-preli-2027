# Night Watch: real-time rule engine (Byte City AI Hackathon, Mission 01)

An HTTP service that receives every event of a simulated banking night and returns the single correct
decision for each one. It runs the bank's fraud rules, which arrive as spoken English.

* `GET /health` returns `{"status":"ok"}`
* `POST /decide` takes one event and returns one decision (Problem Statement §5, §7, §8)

## Status

| Part | State |
|---|---|
| Validation and error codes (400 / 409) | done, tested |
| Per-night state, isolation | done, tested |
| Ordering: out-of-order delivery, duplicates, gap timeout, STALE_SEQ, PAYLOAD_MISMATCH | done, tested |
| Balances, holds, hold capacity per Dhaka hour, freezes, analyst verdicts, INTERNAL credits | done, tested |
| All built-in facts and all 40+ features of the keyword table | done, tested |
| Rule evaluator (operators, missing values, strict types, NFC + case folding) | done, tested |
| English → rule compiler, step 1: **rule-based parser, no AI** (`app/compiler/rulebased.py`) | done: all 229 test texts; Night 0 40/40 with no key and no seed cache; 83–84% on unseen wording (first try) |
| English → rule compiler, step 2: LLM fallback for texts the parser refuses | done: 20/20 corpus via OpenRouter `deepseek/deepseek-v4.1-flash-1017`; used only if `OPENAI_API_KEY` is set |
| Night 0 replay | 40/40 checks, also with 25 nights running at once |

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
* **AI coding assistant:** **Claude Code** (Anthropic), used to write code, tests and documentation.
  *Team: add any other assistants you used.*
* **Contest material:** the worked examples in `app/compiler/prompt.py` and the translations in
  `rule_cache.seed.json` are the practice-night (Night 0) rules and the compiled forms given in the organisers'
  *Night Watch Rule Language* document §1.7. Hidden nights use other rule texts, so these only serve as examples
  and test fixtures.
* **Deployed commit:** `<fill in the commit hash of the deployed version>`

## Run locally

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
# settings go in night-watch/.env (gitignored), or in real environment variables:
#   OPENAI_BASE_URL=https://openrouter.ai/api/v1  OPENAI_MODEL=deepseek/deepseek-v4.1-flash-1017  OPENAI_API_KEY=sk-or-...
# without a key, the rule-based parser translates everything it can; texts it refuses never match
.venv/bin/python -m uvicorn app.main:app --port 8000 --workers 1
```

## Test

```bash
.venv/bin/python -m pytest -q tests                                                  # 27 unit/integration tests
python3 -I scripts/replay_night.py ../problems/Night_Watch_Night_0.json --url http://127.0.0.1:8000 -v
OPENAI_API_KEY=sk-... .venv/bin/python scripts/compile_check.py --repeat 3           # LLM translation accuracy
OPENAI_API_KEY=sk-... .venv/bin/python scripts/compile_check.py --text "If the amount is ..."
```

## How it works

```
app/main.py          HTTP, JSON parsing, validation, session lookup
app/validation.py    400 codes: MALFORMED_JSON, MISSING_FIELD, INVALID_FIELD, UNKNOWN_TYPE/SESSION/ACCOUNT
app/session.py       one night: sequencer (pending buffer + gap timer), ledger, decision pipeline §10.2
app/rules.py         condition evaluation, combining matched rules into one decision
app/facts.py         event.* / built-in facts
app/features.py      every f.* feature, written out exactly from the keyword table
app/compiler/        English -> rule: prompt.py (keyword table + conventions + examples), compile.py
rule_cache.seed.json verified translations (exact text -> rule), loaded at start-up
```

* **Ordering.** Events of a night are processed strictly in `seq` order, one at a time, inside a single asyncio
  process. That makes rushes on one account safe without locks. An event that arrives early waits, with its
  HTTP request held open, until the missing seq arrives or `gap_timeout_ms` passes. Then the missing seq is
  given up, and a late copy of it gets `409 STALE_SEQ`.
* **Rules compile in the background.** `SESSION_START` and `RULES_UPDATE` are answered with ACK immediately,
  and compiling starts the moment the event arrives. Only a money event that reaches the rule engine waits for
  the compile, up to about 7 s from its own arrival. Each rule is compiled in parallel, and results are cached
  by exact text.
* **Rule-based compiler (no AI).** Order for each text: exact-text cache, then `app/compiler/rulebased.py`,
  then the LLM only if `OPENAI_API_KEY` is set, then the never-match fallback.
  * The outcome (decision, reason, freeze, stop) comes from the fixed outcome words (`parse_outcome`).
  * The lexer masks quoted values, the comparison phrases ("X or more", "at least", "is not equal to", "is one
    of these:"…), lists of event kinds, "counting this one" and the list headers. Then "both/and",
    "either/or", "all of these:" and "it is not the case that" are parsed as an explicit tree.
  * A clause that describes history is turned into a *signature*: aggregation, event types, key, window,
    counting this one or not, and filter. The signature is matched against `app/features.py` `FEATURES`, so a
    window or combination the table doesn't define becomes an undefined (missing) fact automatically.
  * Other clauses map to `event.*` and built-in facts by phrase.
  * Tests: `tests/test_rulebased.py` (all corpora), `stress/run_corpus.py --compiler rb_adapter:compile_rule`, and
    `stress/probe.py "<text>"` to see what one text compiles to.

## 🔴 Needs a human (in priority order)

1. **API key: optional.** The rule-based parser translates first; the LLM is called only for a text the parser
   refuses, and only if `OPENAI_API_KEY` is set. If you keep the key on the host: OpenRouter +
   `deepseek/deepseek-v4.1-flash-1017`, 20/20 correct. **Top up the OpenRouter balance** (about $0.15 left; a
   low balance causes `402` errors), keep it working until **14 Dec, 10 PM**, and don't rotate the key before then.
2. **Try new phrasings.** Run `stress/probe.py "<text>"` on any wording you can think of, and add wrong ones to
   `stress/hard_corpus.py` (parser) or `tests/rule_corpus.py` (both) with the expected rule. Facts & features
   (18) plus Rule engine (14) depend on the translations.
3. **Spec gap: several matched rules** (`app/rules.py`, `DECISION_MODE` / `REASONS_MODE`). The documents
   don't say how two non-stop matches with different decisions combine. The current default is that the most
   severe decision wins (DECLINE > HOLD > APPROVE), and reason codes come from all matched rules, in evaluation
   order, de-duplicated, with NONE dropped. Ask the organizers if you can; each option can be switched with an
   environment variable.
4. **Hosting.** Requirements:
   * a public HTTPS URL;
   * **one** instance and **one** worker (state is in memory);
   * **never sleeps** (a free tier that spins down after inactivity will time out mid-evaluation);
   * up and **unchanged until 14 Dec, 10 PM** (rulebook §3.1: any change after the deadline sets the score to zero).
   * not a localhost link or an expiring tunnel.

   The Dockerfile works on Render (paid Starter), Railway, Fly.io (`min_machines_running = 1`), or a small VPS.
   After deploying, run `replay_night.py` against the public URL.
5. **Submission** before 10:00 PM, by the team leader:
   * the public HTTPS base URL;
   * the GitHub repo link and the **commit hash of the deployed version**;
   * the explanation video, if the form asks for it.

   Keep the repo private until 22:00, then make it public or share it with the organisers.

## 🟡 Judgement calls already made (review if time allows)

* **Compile failure → never 422** (`app/session.py`). A rule that fails to compile keeps its previous
  translation (same id), or otherwise never matches. The answer is still ACK, because 422 is never the expected
  answer.
* **Duplicate detection** ignores `received_at` (a re-delivery may carry a new receive time); any other
  difference gives `PAYLOAD_MISMATCH`.
* **Gap timeout.** After one timeout, every missing seq below the lowest waiting event is given up together,
  so several lost events in a row don't add up past the 8 s limit.
* **Validation extras.** These return `INVALID_FIELD`: negative day counts, `received_at` earlier than `ts`,
  an empty `session_id`, and `seq` < 1.
* **`event.*` paths** outside the keyword table (e.g. `event.ts`, `event.seq`) count as missing.
