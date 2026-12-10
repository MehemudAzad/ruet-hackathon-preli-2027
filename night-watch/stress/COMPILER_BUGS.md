# Rule-based compiler: bugs found by independent testing (10 Dec, ~21:00)

Scope: `app/compiler/rulebased.py` (the deterministic English -> rule parser) plus its wiring in `compile.py`.
Nothing in the repo was changed while testing. The test scripts live outside the repo, in
`scratchpad/` (`t1_keywords.py` ... `t7_format.py`, `c1.txt`, `c2.txt`).

Every repro below can be run with the existing helper:

```bash
.venv/bin/python stress/probe.py "<condition + outcome text>"
```

Throughout, **"dies"** means the parser refuses the text. The rule then falls back to its previous translation, or to
"never matches" (README, judgement calls), and the LLM is tried first only if a key is set.
**"Silent"** means the parser accepts the text and compiles it to the *wrong* rule, with no error and no fallback.
Silent bugs are worse, because they also skip the LLM fallback.

## What was tested, and what passed

Tests were written from the spec (Rule Language §1.4 operators, §1.6 feature semantics, §1.7 desk conventions, §2
keyword table), not from the parser code. They ran with no API key and no seed cache.

| Suite | Result |
|---|---|
| Every keyword (45 features, built-ins, event fields), 2+ phrasings each, up to 6 comparators | 587 / 595 |
| Grouping, nesting (5 levels), empty groups, typed values, quoting, Bangla, outcome placement | 65 / 69 |
| Near-miss features that must come out *undefined* (wrong window / key / inclusion) | about 40 / 42 |
| Surface noise (curly apostrophes, case, tabs, newlines, no final period) | all OK except the cases in bug 9 |
| Normal texts | compile in a few ms |

The failures are the nine bugs below. They are ordered by how likely they are to cost marks.

---

## Bug 1: a numeric list (`is one of these: 22, 23, 0, 1`) is not parsed (dies)

**Severity: high** (an overnight hour window is a natural rule; a 22-to-3 window cannot be written with `>=`/`<=` alone).

| | |
|---|---|
| Text | `the hour a clock in Dhaka showed when this happened is one of these: 22, 23, 0, 1` |
| Also fails | `...is none of these: 9, 10, 11`, `the amount is one of these: 100, 200` |
| Expected | `{"fact":"txn.hour","op":"in","value":[22,23,0,1]}` |
| Actual | `RuleParseError`; the whole rule is lost |

Cause: in `Lexer.run` ([rulebased.py:145](app/compiler/rulebased.py#L145)) the list-element pattern `val` accepts
quoted strings, event-kind tokens, age bands, UPPER_CASE enums and plain enum words, but not bare numbers.

Suggested fix: add `-?\d+` (and `the number N` / `the string "..."` tokens) to `val` and keep the element's type.

---

## Bug 2: a filter said as `whose amount is ...` or `each 100 Taka or less` is not parsed (dies)

**Severity: high.** `f.small_card_10m` is *the* card-testing feature and `f.dev_big_60m` is the device-count feature;
the keyword table itself defines both with "whose amount is ...".

| Text | Result |
|---|---|
| `the same card made 3 or more earlier card payments of 100 Taka or less in the 10 minutes before this one` | OK (`f.small_card_10m`) |
| `... earlier card payments whose amount is 100 Taka or less in the 10 minutes ...` | dies |
| `... earlier card payments with an amount of at most 100 Taka in the 10 minutes ...` | dies |
| `... earlier card payments that were 100 Taka or less in the 10 minutes ...` | dies |
| `... earlier card payments, each 100 Taka or less, in the 10 minutes ...` | dies |
| `the number of earlier card payments of the same card whose amount is at most 100 in the 10 minutes before this event is 3 or more` | dies |
| `this device made 3 or more earlier transfers or MFS cash-outs whose amount is 10000 Taka or more in the 60 minutes ...` | dies |
| `the number of earlier transfers or MFS cash-outs of the same device whose amount is at least 10000 in the 60 minutes before this event is 3 or more` | dies |
| `the number of earlier card payments of this card of 100 Taka or less in the 10 minutes ... is 3 or more` | dies (the word before `of` is "card") |

Cause: the inner comparison is only recognised as a feature filter when it directly follows `of / worth / each / for / at`
and the word two tokens back is an event kind or a short list of nouns ([rulebased.py:373-379](app/compiler/rulebased.py#L373)).
`whose`, `with an amount of`, `that were` and `of this card of` are not covered, so the clause is read as two
comparisons and rejected ([rulebased.py:383](app/compiler/rulebased.py#L383)).

Suggested fix: treat any comparator that appears *before* the window and *after* an event-kind or `card` / `device`
noun, or after `whose (event.)?amount is`, as a filter.

---

## Bug 3: `, each of 100 Taka or less` after the window is read as a condition on the current event (silent)

**Severity: medium** (wrong rule; only for this word order).

| | |
|---|---|
| Text | `the same card made at least 3 earlier card payments in the 10 minutes before this one, each of 100 Taka or less` |
| Expected | `f.small_card_10m gte 3` |
| Actual | `all[ f.card_count_10m gte 3 ; event.amount lte 100 ]` |

Cause: the lexer only attaches `, each of ...` to the counted payments when it is followed by a comma or by
"in the N minutes" ([rulebased.py:122-123](app/compiler/rulebased.py#L122)). At the end of the sentence it becomes a second
clause about the *current* event's amount, which is a different meaning.

Suggested fix: when a clause starting `each of / each for / each worth` follows a feature clause that has a count and
a window, bind it as that feature's filter, whatever follows it.

---

## Bug 4: an outgoing-payments list with fewer than four kinds compiles to `f.out_count_*` (silent)

**Severity: medium to high.** Rule Language §1.7 says outgoing payments are *always* said with their four kinds, and
the rule-trap text says a rule "may, on purpose, mention something the keyword table does not define". A three-kind
phrase is therefore a plausible deliberate trap whose correct translation is an undefined fact.

| Text | Expected | Actual |
|---|---|---|
| `this account made 3 or more outgoing payments (transfers and MFS cash-outs) in the 10 minutes before this one` | undefined | `f.out_count_10m gte 3` |
| `this account made 3 or more outgoing payments (transfers, MFS cash-outs or card payments) in the 10 minutes ...` | undefined | `f.out_count_10m gte 3` |
| `this account made 3 or more transfers or card payments in the 10 minutes ...` | undefined | undefined (OK) |

Cause: the presence of the words "outgoing payments" adds all four kinds
([rulebased.py:527-528](app/compiler/rulebased.py#L527)), whatever the parenthesis lists. The two-kind phrase without
those words is handled correctly, which shows the signature matching itself is fine.

Suggested fix: when "outgoing payments" is followed by a parenthesis, take the kinds from the parenthesis and compare
them to the four.

---

## Bug 5: `home_geo` with `one of / none of / contains any` maps to `txn.geo_is_home` (silent)

**Severity: medium.**

| Text | Expected | Actual |
|---|---|---|
| `the customer's home city is one of these: "Dhaka"` | `event.customer.home_geo in ["Dhaka"]` | `txn.geo_is_home in ["Dhaka"]` (never matches: boolean vs string) |
| `the customer's home city is none of these: "Dhaka", "Khulna"` | `event.customer.home_geo not_in [...]` | `txn.geo_is_home not_in [...]` |
| `the customer's home city contains any of these, ignoring case: "dha"` | `event.customer.home_geo contains_any [...]` | `txn.geo_is_home contains_any [...]` |
| `the customer's home city is "Rajshahi"`, `... is not equal to "Dhaka"` | correct | correct |

Cause: the home-city branch only returns `event.customer.home_geo` when the value is a single quoted or string value
([rulebased.py:727-731](app/compiler/rulebased.py#L727)); a *list* value falls through to `txn.geo_is_home`.

Suggested fix: also take the `home_geo` branch for `in`, `not_in` and `contains_any` (the list ops never apply to the boolean).

---

## Bug 6: `the account is more than 90 days old` compiles to `event.account_id > 90` (silent)

**Severity: medium.**

| Text | Expected | Actual |
|---|---|---|
| `the account is more than 90 days old` | `event.customer.account_age_days gt 90` | `event.account_id gt 90` |
| `the customer's account is 90 days old or less` | `account_age_days lte 90` | dies |
| `the customer's account was opened more than 90 days ago` | OK | OK |

Cause: the account-age pattern expects exactly one word between `is` and `days old`
([rulebased.py:749](app/compiler/rulebased.py#L749)); "more than 90" is three, so the later `the account is` branch
for `event.account_id` ([rulebased.py:845](app/compiler/rulebased.py#L845)) wins.

Suggested fix: match `account (is|was) .* days old` (or any `days old` after "account") before the `event.account_id` rule.

---

## Bug 7: a plain-word negation is dropped and the opposite condition compiles (silent)

**Severity: low likelihood, high impact.** The desk's conventions say negation is `is not equal to` or
`it is not the case that`, so these phrasings should not occur. But the parser inverts the meaning instead of refusing,
which skips the LLM fallback.

| Text | Expected (if refused) | Actual |
|---|---|---|
| `the customer is not elderly` | refuse | `segment eq "ELDERLY"` |
| `the card was not used online` | refuse | `entry_mode eq "ONLINE"` |
| `the transfer was not sent by NPSB` | refuse | `rail eq "NPSB"` |
| `the payee is not a confirmed fraudster` | refuse | `counterparty.confirmed_fraud eq true` |
| `the customer has not logged in successfully tonight` | refuse | `event.success eq true` |

Cause: the plain-word flags (segment, rail, entry mode, confirmed fraud, login success) read the enum word and ignore a
preceding `not`. (The `is_new` and `geo_is_home` branches do look for negation words.)

Suggested fix: if a plain-word clause contains `not` / `n't` / `never` / `no` and is not one of the recognised
patterns, raise `RuleParseError`. A refusal costs one rule; a silent inversion can cost the whole night.

---

## Bug 8: a feature with a non-table threshold kills the whole rule instead of one leaf (dies)

**Severity: medium to low.** Rule Language §1.6 item 5: something the table does not define must be a *missing* fact,
and the rest of the rule must still evaluate.

| Text | Expected | Actual |
|---|---|---|
| `the same device had 3 or more transfers or MFS cash-outs of 20000 Taka or more in the 60 minutes before this one` | undefined leaf (the table only has 10000) | dies |
| `the same card made 3 or more earlier card payments of 50 Taka or less in the 10 minutes before this one` | undefined leaf (the table only has 100) | dies |
| `the number of different payees this account paid in the 60 minutes before this one is 3 or more` | undefined leaf | dies |

Consequence: if such a leaf sits under an `any` or a `not`, the other branches would have decided the rule. With
"dies" the rule never matches at all.

Cause: `raise RuleParseError(f"filter {k} {v} is not a feature filter")` ([rulebased.py:620](app/compiler/rulebased.py#L620))
and the other raise paths.

Suggested fix: where the signature is recognisably a history feature but matches nothing, return an `undefined:` leaf
(as `resolve` already does at [rulebased.py:713](app/compiler/rulebased.py#L713)) instead of raising.

---

## Bug 9: whitespace handling

**Severity: low** (real rule texts are not like this), but cheap to fix.

1. **Double spaces between words break the outcome stripping.** The full Night 0 rule with every space doubled gives
   `could not isolate the condition (2 parts)`. Double spaces after commas are fine.
   Suggested fix: `re.sub(r"\s+", " ", text)` at the start of `compile_when` / `strip_outcome`.
2. **Long whitespace runs take quadratic time**, measured on `"If" + whitespace * n + <normal rule>`:

   | whitespace chars | space | newline | tab |
   |---|---|---|---|
   | 300 | 33 ms | 25 ms | 24 ms |
   | 1000 | 369 ms | 311 ms | 298 ms |
   | 2000 | 1.1 s | 1.2 s | 1.2 s |
   | 4000 | 5.1 s | 4.9 s | 5.0 s |
   | 20000 | 119 s | n/a | n/a |

   The parser runs synchronously inside the single asyncio loop ([compile.py:292](app/compiler/compile.py#L292)), so a
   pathological text would stall every night, not just its own. The collapse in item 1 removes this too. (The slow
   regex was not profiled; the optional-whitespace groups in the lexer's include/exclude patterns,
   [rulebased.py:107-125](app/compiler/rulebased.py#L107), are the likely source.)

Also noted, all fail safe (the rule dies or becomes undefined): `50,000` with a separator, an em dash instead of a
comma, markdown `**bold**`. The spec says these never occur.

---

## Smaller issues (fail safe, or very unlikely)

* `the customer is aged 26 to 35` dies; only `aged 60 or more` and the literal bands (`"26-35"`) are handled.
* `the customer's own account is "A-113"` compiles to *undefined*; `the account is "A-113"` works.
* `5 or more different MFS agents were used by this account in the 90 minutes before this one` (passive voice, no
  "counting this one") compiles to *undefined*; the active form with "counting this one" works.
* A list that mixes bare quoted values with `the string "..."` splits into a wrong extra clause:
  `the memo is one of these: "7000", the string "8000"` -> `all[ memo in ["7000"] ; undefined eq "8000" ]`.
* `the largest earlier card payment of the same card in the 120 minutes before this one is 500 Taka or more`
  compiles to `f.card_max_120m`, although "earlier" says the current event is excluded. `... not counting this one`
  correctly becomes *undefined*, so only the bare "earlier" wording is ambiguous.

## Suggested regression tests

Each line is `text -> expected leaf`, appended to the outcome `, decline it as card testing and keep checking the rest.`

```
the hour a clock in Dhaka showed when this happened is one of these: 22, 23, 0, 1 -> txn.hour in [22,23,0,1]
the same card made 3 or more earlier card payments whose amount is 100 Taka or less in the 10 minutes before this one -> f.small_card_10m gte 3
this device made 3 or more earlier transfers or MFS cash-outs whose amount is 10000 Taka or more in the 60 minutes before this one -> f.dev_big_60m gte 3
the same card made at least 3 earlier card payments in the 10 minutes before this one, each of 100 Taka or less -> f.small_card_10m gte 3
this account made 3 or more outgoing payments (transfers and MFS cash-outs) in the 10 minutes before this one -> undefined gte 3
the customer's home city is one of these: "Dhaka", "Khulna" -> event.customer.home_geo in ["Dhaka","Khulna"]
the account is more than 90 days old -> event.customer.account_age_days gt 90
the customer is not elderly -> refuse (no silent inversion)
the same device had 3 or more transfers or MFS cash-outs of 20000 Taka or more in the 60 minutes before this one -> undefined gte 3 (rule survives)
```

Fixing 1, 2, 4, 5 and 6 should be small, local changes to the lexer or `resolve`. After any fix, rerun the full
suite (`pytest tests stress/test_engine_stress.py`, 342 tests) and the Night 0 replay.

---

## Status after fixes (10 Dec, ~21:10)

Every repro above was re-run through the production path (`RuleCompiler.compile_text`, no key). The regression cases
are in `stress/test_parser_guards.py`.

| Bug | Status |
|---|---|
| 1 numeric lists | **Fixed**: `txn.hour in [22, 23, 0, 1]`, `none of these: 9, 10, 11`, `amount in [100, 200]` |
| 2 "whose amount is …" filters | **Fixed** for "whose amount is", "with an amount of", "that were" and "the number of … is N or more". `, each 100 Taka or less,` (no "of") is still refused (safe) |
| 3 ", each of 100 Taka or less" at the end | **Fixed**: `f.small_card_10m` |
| 4 outgoing payments with fewer than four kinds | **Fixed**: undefined; the four-kind wording still gives `f.out_count_*` |
| 5 home city with a list | **Fixed** (in / not_in / contains_any → `event.customer.home_geo`) |
| 6 "the account is more than 90 days old" | **Fixed**: `account_age_days gt 90` ("90 days old or less" is refused, safe) |
| 7 plain-word negation | **Refused** (guard in `compile.py`), never inverted |
| 8 a threshold the table doesn't define | **Fixed**: an undefined leaf, the rest of the rule still evaluates |
| 9 whitespace | **Fixed**: whitespace outside quotes is squashed before parsing (double spaces OK; 2000 spaces 0 ms) |
| aged 26 to 35 | **Fixed**: `"26-35"` |
| own account "A-113" | **Fixed**: `event.account_id` |
| mixed list with `the string "…"` | **Fixed**: `memo in ["7000", "8000"]` |
| passive "MFS agents were used by …" | not changed |
| bare "earlier" + card max 120 | not changed (ambiguous wording) |

Checks after the fixes: 414 tests, `paraphrase_fuzz.py` 1474/1474, `audit/mutate.py` 0 wrong, `audit/probes.py` 0
wrong, Night 0 40/40, stress night 255/255, `robustness.py` 0 failures.
