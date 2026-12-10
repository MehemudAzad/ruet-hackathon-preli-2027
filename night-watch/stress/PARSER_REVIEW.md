# Rule-based parser review: 10 Dec, about 20:25

Tested `app/compiler/rulebased.py` with the LLM off. The tests were written before reading the parser's code.

## How it was tested

| Test | Result before fixes | Result after fixes |
|---|---|---|
| `stress/paraphrase_fuzz.py`: 255 known-answer texts (CORPUS, HARD, BLIND 1–4) × meaning-preserving rewordings | 1468 / 1474 OK, **6 WRONG** | **1474 / 1474 OK**, 0 refused |
| `stress/blind4_corpus.py`: 45 new blind texts | 45 / 45 | 45 / 45 |
| Hand probes: negation, age bands, enum words, "this/that amount" | 3 bug families (below) | fixed or refused |
| `stress/test_parser_guards.py`: 29 regression cases | 20 fail | 29 / 29 |
| `pytest tests stress/` | 342 pass | 371 pass |
| Night 0 replay, server with no LLM key | 40 / 40 | 40 / 40 |
| `stress/hidden_night.json` replay | — | 255 / 255 |
| Speed: 300-value list, 200 clauses, 20,000-char junk input | — | 11 ms, 17 ms, 38 ms (no slow-regex blowup) |

## Bugs found

All 3 were **silent**: the wrong rule passed lint. The parser runs before the LLM, so the LLM never got a chance to correct them.

1. **Inline negation dropped, so the rule meant the opposite.** Examples:
   - "the transfer was not sent by RTGS" → `rail eq RTGS`
   - "the rail isn't RTGS" → same
   - "the customer is not a student", "the payee is not a confirmed fraudster", "the login was not successful", "the amount is not 500 Taka or more" and "the account did not make 3 or more …" all lost their *not* the same way.

   The spec's own wording for negation (`it is not the case that`, `is not equal to`) works. Any other "not" was ignored. This is the worst of the three: a flipped DECLINE+freeze rule freezes the wrong accounts.
2. **Age band compared to a number.** "aged at least 60" became `age_band gte 60`, and "aged 25 or less" became `lte 25`. age_band holds strings, so these rules never match. "aged 18 to 25" became `eq 25`. Only "aged 60 or more" was correct.
3. **"this amount" picked up the previous clause's subject.** "… the hour on a clock in Dhaka is less than 6 and this amount is 10000 or more" became `txn.hour gte 10000`. It only went wrong when no "Taka" followed the number. The cause was the anaphora regex at `rulebased.py:683`, which treated "this amount" like "that amount".

## Fixes (local, not committed)

- `rulebased.py:682-687`: "this amount" is no longer anaphora; it resolves to `event.amount`. "that hour" / "that amount" still refer back to the previous clause.
- `compile.py` `_guard_negation`: a not / n't / never / no / nor / neither / without that the parser does not handle (outside quotes) makes the rule-based path **refuse**. The rule then goes to the LLM. The handled phrases are allow-listed in `_NEG_HANDLED`:
  - it is not the case that
  - is not equal to
  - no more / less than
  - not counting
  - never paid
  - don't check …
  - with no fraud reason
  - not made in … home
- `compile.py` `_guard_age_band`: a number compared with age_band becomes the band(s), e.g. `gte 60` → `eq "60+"` and `lte 25` → `eq "18-25"`. If the number is not on a band boundary, the rule is refused. "the number 60" keeps its literal value.

**Trade-off:** a refused rule needs the LLM. With no OpenRouter credit it never matches, which is still safer than a flipped rule.

## Still refused (handled by the LLM; correct but slower)

- "the login did not work"
- "the account is 7 days old or less"
- "made no outgoing payments …"
- deeply nested "either … or" inside "it is not the case that"

Teach the parser these only if the hidden texts turn out to use them.
