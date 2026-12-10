# Night Watch stress test: findings (10 Dec)

## Update, ~20:00: the rule-based compiler is built (`app/compiler/rulebased.py`)

No AI and no API key. In `compile.py` it runs after the exact-text cache and before the optional LLM. Results with
no key and no seed cache:

| Check | Before | After |
|---|---|---|
| Night 0 | 40/40 (only via the seed cache) | 40/40 |
| Night 0 reworded | 36/40 | 40/40 |
| Simulated hidden night (`stress/hidden_night.json`) | 162/255 | 255/255 |
| Corpus written while building (20 old + 69 hard) | 3/89 | 89/89 |
| **Blind set 1** (45 texts written by an agent that never saw the parser) | — | **38/45 on first run** (84%), 45/45 after general fixes |
| Blind set 2 (40 deliberately chatty, out-of-spec texts with filler) | — | 14/40 on first run, 40/40 after fixes |
| **Blind set 3** (35 texts in the Night 0 register: closest to the hidden nights) | — | **29/35 on first run** (83%), 35/35 after fixes |
| **Teammate's cases** (`tests/translation_cases.json` on origin/main, 20 texts) | — | **20/20 on first run** |
| All tests (`pytest tests stress/test_engine_stress.py`) | 26 | 339 |
| Request latency, simulated hidden night | — | median under 1 ms, max 16 ms (Windows timer step); compile at most 1.4 ms per rule |

The blind first-run score is the honest estimate for new wording. Safety measures:
* a clause the parser can't place raises an error instead of guessing (a guess under "not" would fire always);
* a parse that loses a number or quoted value from the text is rejected (`lint`; 0 false alarms on 121 texts);
* a rejected rule falls back to its previous translation, or never matches;
* worst compile time is 1.4 ms.

Worktree `worktree-stress-test`, nothing committed. Everything new is in `night-watch/stress/`.

## 1. There is no rule-based English → rule compiler

`app/compiler/compile.py` translates a rule's condition **only through the OpenAI API**. Without `OPENAI_API_KEY`:

* a text that is byte-identical to one in `rule_cache.seed.json` (only the 3 Night 0 texts) compiles;
* **every other text raises `CompileError`**, and `session.py::_fallback` turns the rule into `{"any": []}`, a rule
  that never matches and reads no facts.

The only deterministic part is `parse_outcome` (decision / reason / freeze / stop). It is correct on all 89 test
texts, including quoted decision and reason words.

### Proof

| Test | Result |
|---|---|
| Night 0 as given | 40/40 |
| Night 0 with "2 or more times" → "at least 2 times" (legal under §1.7) | **36/40**: HOLD becomes APPROVE, the rule doesn't match, the fact is null |
| `stress/run_corpus.py`: 89 rule texts (20 old + 69 hard) | **3/89 compile** (the Night 0 texts), 86 fail |
| `stress/hidden_night.json`: 26 events, 2 rulesets, 9 features/built-ins, new wording | **162/255 checks (64%)**: every rule and fact check lost, plus balance and freeze checks |

### What that costs (§11)

| Dimension | Marks | Without a compiler |
|---|---|---|
| Facts & features | 18 | ~0: every fact comes back `null`, or `{}` when no rule reads anything |
| Rule engine | 14 | Only events where the default happens to be right pass |
| Consequences (Taka) | 12 | 0: nothing is held or declined, so Saved = 0 |
| Ledger | 10 | Partly lost: balances drift after every wrong APPROVE (graded against your own night, so it doesn't snowball) |
| Others (concurrency, ordering, idempotency, validation, isolation) | 46 | Not affected by translation |

**About 35–44 of 100 marks depend on translating hidden-night wording.**

## 2. Hard test cases (`stress/hard_corpus.py`, 69 cases)

Same format as `tests/rule_corpus.py`, so `compile_check.py`'s comparator scores any compiler. Run any compiler
against it with `stress/run_corpus.py --compiler module:function`. Categories, and why each one breaks a
hand-written parser:

| Category | Example trap |
|---|---|
| Comparator words | "at least" / "no more than" / "more than" / "something other than"; negative numbers; numbers > 32 bits |
| Feature by **key** | failed logins *on this device* (`f.dev_fail_30m`) vs *by the customer* (`f.failed_logins_30m`); cash-outs by customer 60m vs account 10m |
| Feature by **window** | card payments in 5/10/15/30 min map to 4 differently named keywords; **20 min → undefined**; failed logins 50 min → undefined |
| Feature by **include-current** | outgoing sum 30m *counting this one* = `f.out_sum_30m_inc`, *not counting* = `f.out_sum_30m`, 60m *counting* → **undefined**; senders to payee 60m counting = `f.senders_to_cp_60m`, not counting = `f.payers_60m`, 15m not counting → undefined; largest card payment 120m not counting → undefined |
| Feature by **kind** | latest transfer memo (`f.last_memo`) vs transfer-or-cash-out memo (`f.last_out_memo`); latest successful vs failed login |
| Threshold built into the feature | "transfers of 10000 Taka or more from this device" → `f.dev_big_60m`: 10000 is NOT a leaf |
| Undefined under `not` | "it is not the case that [undefined thing]" → always **true** |
| Plain-word enums | "aged 60 or more" → `age_band eq "60+"` (not a number); "at a point of sale" → `POS`; "sent by RTGS" |
| Strict types | "equals null" → `eq null` (never true, unlike `is_missing`); "the string \"true\""; "the number 60" |
| Lists | commas, "and", "or", "hold", "decline" **inside quotes**; Bangla/Banglish; leading/trailing spaces kept; empty list (`not_in []` true, `contains_any []` false); empty-string element |
| Empty groups | "all of an empty list of conditions" → `{"all": []}` (true); "any one of an empty list" → false |
| Nesting | 5 levels mixing "all of these", "either … or", "both … and", "any one of these", "it is not the case that" |
| Outcome placement | outcome first, last, or split over 2–3 sentences |
| Night 0 trap | "it's a transfer to a payee they have never paid before" → only `counterparty.is_new eq true`, no `event.type` leaf |

## 3. Engine (everything except translation)

`stress/test_engine_stress.py`: **84/84 pass** (plus the original 26). Expected answers were taken from the spec
text. No engine bug found. Covered:

* **Validation (55 cases):** null vs absent `first_seen`; amount of 0, negative, float, bool or string; rail case;
  bad timestamps; non-integer seq; UNKNOWN_TYPE vs MISSING_FIELD; UNKNOWN_ACCOUNT on an INTERNAL payee; bad bodies;
  an invalid event takes no seq turn.
* **Ledger:** INTERNAL hold then FRAUD or LEGIT; credits into frozen accounts; verdicts on non-HOLD, future,
  given-up or non-money seqs; FRAUD on an approved or declined transfer marks the payee; hold capacity across
  midnight, capacity 0, no refund of capacity; freeze together with a HOLD match.
* **Ordering:** duplicates while pending; PAYLOAD_MISMATCH; repeated STALE_SEQ; a 30-event rush with a credit in
  the middle; 3 lost seqs finish in under 4 s.
* **Facts:** reported set (after stop, disabled rules, `event.*`); window boundaries; history includes declined
  events and events before RULES_UPDATE; strict-type distinct counts.
* **Rule order:** id tie-break by code point.

Judgement calls to be aware of (no clear spec answer): all lost seqs given up after one gap timeout; extra
INVALID_FIELD checks; a gap timer re-armed while a slow compile runs (only matters with an LLM).
Harness note: `tests/helpers.CUST` is a shared dict, so a test that changes it in place affects later tests.

## 4. Open spec question (unchanged)

Several non-stop rules matching with different decisions: the code uses "most severe wins". Note: Problem Statement
§10.2 step 6 says "the final decision is DECLINE **and** any matched DECLINE rule has freeze". Under "most severe
wins" the first half is always implied by the second, which slightly suggests the authors imagined a matched DECLINE
rule *not* deciding (for example "first matched rule decides"). Not conclusive; ask the organizers if possible.
