# Parser and engine audit: bugs found (10 Dec, ~20:45)

Tested against `main` at `d9b5c67`, rule-based path only (no LLM key), through the production compile path
(`RuleCompiler.compile_text`, lint gate on, cache cleared). No code was changed.

**WRONG** = the parser silently produced a different rule (dangerous: the LLM is never asked).
**REFUSED** = the parser gave up (safe: previous translation, the LLM, or never-match).

To reproduce one text: `python stress/probe.py "<text>"`. Audit scripts: `stress/audit/` (see the end).

## Parser bugs (most dangerous first)

### 1. Unknown comparison word + number silently becomes `eq` (HIGH)

| Text | Got | Expected |
|---|---|---|
| "If the amount is greater than 5000 Taka, …" | `event.amount eq 5000` | `gt 5000`, or refuse |
| "If the amount exceeds 5000 Taka, …" | `eq 5000` | `gt 5000`, or refuse |
| "If the amount is above / under / up to 5000 Taka, …" | `eq 5000` | refuse |
| "If the amount is between 100 and 5000 Taka, …" | `all(eq 100, eq 5000)` | refuse |

Cause: `Clause.trailing_value` in `rulebased.py` takes the last number as an `eq` value when no known comparison
phrase was found. §1.7 bans "above / under / up to / between / within / over / below", but "greater than" and
"exceeds" are not banned.
Fix idea: in `trailing_value`, refuse when the clause has any comparative word (`greater|exceed|above|below|under|
over|up to|between|within|higher|lower|beyond|bigger|smaller`); add `greater than` → `gt` to the lexer.

### 2. Negation dropped (HIGH): teammate's bug 1, more repros to cross-check

| Text | Got | Expected |
|---|---|---|
| "the transfer was not sent by RTGS" | `rail eq RTGS` | `neq`, or refuse |
| "the payee has not been confirmed as a fraudster" | `confirmed_fraud eq true` | `eq false`, or refuse |
| "the card was not used online" | `entry_mode eq ONLINE` | refuse (or `neq`) |
| "the customer isn't a student" | `segment eq STUDENT` | refuse (or `neq`) |
| "the login did not succeed" | `success eq true` | `eq false` |
| "the customer has not changed devices 30 minutes ago or less" | `mins_since_device_change lte 30` | refuse |

Must keep working (correct today): "the event was **not made in** the customer's usual city" → `txn.geo_is_home eq
false`; "it's a transfer to a payee they have **never paid** before" → `is_new eq true`; "**no more than** 500" →
`lte 500`; "with **no fraud reason**".

### 3. "neither … nor" and "unless" (HIGH if ever said; §1.7 says "unless" is never used)

| Text | Got | Expected |
|---|---|---|
| "If neither the amount is 5000 Taka or more nor the payee is new, …" | `counterparty.is_new gte 5000` (garbage) | refuse |
| "Hold it … unless the amount is 5000 Taka or more." | `amount gte 5000` (the opposite) | refuse |

Fix idea: refuse when the condition contains `neither`, `nor`, `unless`, `except`, `otherwise`.

### 4. "the same amount" / "that X" borrows the previous clause's fact (MEDIUM): teammate's bug 3, more cases

| Text | Got | Expected |
|---|---|---|
| "both the hour a clock in Dhaka showed is 3 or more and the same amount is 500 or more" | `txn.hour gte 500` | `event.amount gte 500` |

Cause: the "that hour / the same … / this …" shortcut in `resolve()` reuses the previous fact for any noun.
Fix idea: delete that shortcut entirely. Normal resolution already maps "that hour" → `txn.hour` and
"this amount" / "the same amount" → `event.amount`. Re-check the corpus case "…is 1 or more and that hour is 4
or less" afterwards.

### 5. Age band compared as a number (MEDIUM): teammate's bug 2

"the customer is aged at least 60" → `age_band gte 60` (never matches). Expected `age_band eq "60+"`. Also check:
"aged more than 59", "aged 46 or more" (→ refuse, since 46 is not a band start unless mapped to `in ["46-59","60+"]`).

### 6. Keyword-table wording for some event fields not recognised (MEDIUM)

| Text | Got | Expected | Score impact |
|---|---|---|---|
| "the customer's own account at the bank is \"A-7\"" | `undefined eq "A-7"` | `event.account_id eq "A-7"` | yes (present on money events) |
| "the customer's home city is none of these: \"Dhaka\", \"Khulna\"" | `txn.geo_is_home not_in […]` | `event.customer.home_geo not_in […]` | yes |
| "the account saved as a payee is \"X-9\"" | `event.counterparty.account_id eq "X-9"` | `event.beneficiary.account_id eq "X-9"` | yes (counterparty exists on transfers) |
| "how the password was reset is \"SMS_OTP\"" | `undefined eq` | `event.method eq` | none (only on PASSWORD_RESET, never reaches rules) |

Fix ideas: "own account" / "account at the bank" → `event.account_id`; home city/district with a quoted value or
a list → `event.customer.home_geo` (the existing check only handles a single quoted value); "saved as a payee" /
"saved payee" → beneficiary before the payee check; "how the password was reset" → `event.method`.

### 7. Test coverage gaps (LOW)

* Keywords used by **no** test case: `event.account_id`, `event.customer.id`, `event.customer.home_geo`,
  `event.counterparty.account_id`, `event.beneficiary.account_id`, `event.beneficiary.bank`, `event.method`.
* Used by only one case: `event.beneficiary.name`, `event.card_id`, `event.counterparty.first_seen`,
  `event.customer.avg_monthly_out`, `event.device_id`, `event.geo`, `event.merchant.id`, `event.new_device_id`,
  `event.old_device_id`, `event.ref_seq`, `event.source`, `event.verdict`, `f.out_count_20m`, `f.out_sum_90m`.
* Thin operators: `neq` (7 cases), `not_in` (6), `is_missing` (7).

## Refused today (safe, for information)

"is equal to or more than 5000", "300% or more of …", "decline the payment as …", "stop checking further rules",
an outcome in the middle of the condition, a second outcome ("Otherwise hold it"), "the payee is not new",
"no failed logins in the 30 minutes before this one", "the SIM was never swapped".

## What held up (no bugs)

* **1,390 meaning-changing mutations** of every known-answer text (comparison flipped, number changed, time window
  changed incl. to undefined windows, counting-this-one flipped, quoted value changed): **0 failures**.
  The parser never silently ignored a comparison, number, window, include flag or quoted value.
* All 229 known-answer texts; structure: "either A, or B, or C", "both A and B, or C", "it is not the case that"
  scope, "only if / as long as / whenever / in case", quoted values containing "or more", outcome words inside
  quotes.

## Engine bug (ON HOLD, not a parser bug)

Several scattered lost seqs in one out-of-order burst: the 1.5 s gap timeouts add up one after another (10 losses →
11.3 s, past the 8 s limit). 4-line fix in `Session._arm_gap` (count the timeout from the earliest waiting
event's arrival) tested in a separate worktree: worst 1.52 s, 493 tests pass. Not applied, waiting for go-ahead.

## Audit scripts (`stress/audit/`)

* `coverage.py`: keyword and operator coverage of all corpora.
* `mutate.py`: the 1,390 meaning-changing mutations; failures go to `mutation_failures.json`.
* `probes.py`, `probes2.py`: the targeted probes above (field wording, negation, anaphora, comparison synonyms,
  booleans, typed values, structure). Rerun after fixing: every WRONG should become OK or REFUSED.

Put the folder at `night-watch/stress/audit/` (they find the repo from their own location; no path to edit) and
run from `night-watch/`:

```
python stress/audit/coverage.py     # coverage table
python stress/audit/mutate.py       # expect: every row 0 WRONG, 0 IGNORED
python stress/audit/probes.py       # expect: no WRONG lines; REVIEW lines are for eyeballing
python stress/audit/probes2.py      # structure / outcome probes, for eyeballing
```

They need the corpora already in the repo (`stress/hard_corpus.py`, `stress/blind*_corpus.py`,
`tests/rule_corpus.py`, `tests/rule_canon.py`) and no API key (unset `OPENAI_API_KEY` to test the parser alone).
`probes.py` marks a case WRONG by comparing with the expected rule written in the file; after the fixes, a case
that is now refused shows as REFUSED, which is the intended safe result.

**Engine bug update:** the teammate already fixed the gap-timeout bug with a different change in `session.py`.
Do NOT also apply the `engine-stress` worktree fix: both edit the same code.
