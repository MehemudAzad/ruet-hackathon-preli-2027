# Testing a rule parser against our cases

This works for any rule translator, hand-written or LLM-based, in any language. You only need `python3` to
run the grader; it uses the standard library only.

## The files

| File | What it is |
|---|---|
| `tests/translation_cases.json` | 20 cases. Each has an `id`, a rule `text` exactly as the desk speaks it, and the `expected` compiled rule. |
| `scripts/translation_cases.py` | The grader. It compares your outputs with the expected rules. |
| `tests/rule_corpus.py` | The source of the cases. Add new cases here (see the end of this page). |
| `app/compiler/prompt.py` | `SYSTEM_PROMPT` contains a compact keyword table. It lists every feature, grouped by meaning and window, which is handy for writing parser mappings. |

## Steps

1. Read the cases from `tests/translation_cases.json` (`cases` → each `{id, text, expected}`).
2. Run your parser on each `text`.
3. Write your outputs to a JSON file, keyed by case id:

   ```json
   {
     "1": { "when": { ... }, "decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true, "stop": true },
     "2": { ... }
   }
   ```

   A list works too: `[{"id": 1, "rule": {...}}, ...]`. A missing case, or `null`, counts as a failure.
4. Grade (from the `night-watch/` folder):

   ```bash
   python3 scripts/translation_cases.py grade my_outputs.json
   ```

   It prints `OK` or `BAD` per case; for a `BAD` it shows the expected and actual rule side by side. It ends with
   `N/20 cases correct`, and exits with status 0 only when everything passes.

## Rule format your parser must output (Rule Language §1.1)

```
rule      = {"when": condition, "decision": D, "reason": R, "freeze": bool, "stop": bool}
condition = {"fact": "<keyword>", "op": "<op>", "value": <value>}
          | {"all": [condition, ...]} | {"any": [condition, ...]} | {"not": condition}

op = eq | neq | gt | gte | lt | lte | in | not_in | contains_any | is_missing
D  = APPROVE | HOLD | DECLINE
R  = ACCOUNT_TAKEOVER | MULE_ACTIVITY | SOCIAL_ENGINEERING_SCAM | CARD_TESTING | DORMANT_REACTIVATION | NONE
```

Example, case 3:

> "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was
> swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."

```json
{"when": {"all": [{"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
                  {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]},
 "decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": false, "stop": false}
```

## How outputs are compared

* **Order inside `all` / `any` does not matter.** `all` inside `all` (and `any` inside `any`) is flattened, and a
  group with one child is the same as the child.
* **`"undefined"` in an expected rule** means the text names something the keyword table does not define, such
  as a risk score or a window the table doesn't list. Any fact name that isn't a keyword is accepted there
  (we write `undefined:<what>`). It must still be a leaf with the right operator and value; don't drop it.
* **Values are type-strict:** `1` is not `true`, and `7000` is not `"7000"`. Lists must keep the order the text
  says them in.
* **`is_missing`** ignores its value; use `null`.
* `decision`, `reason`, `freeze` and `stop` must match exactly.

## Traps these cases test

* "it's a transfer to a payee they have never paid before" is **one** leaf: `counterparty.is_new eq true`.
  Don't add an event-type check.
* Feature windows exist **only as listed** in the table. "Outgoing payments in the 45 minutes before" has no
  keyword, so it is undefined. "Failed logins in the 25 minutes before" is `f.failed_25m`, and "outgoing
  payments in the 60 minutes before" is `f.out_cnt_60m`. Neither follows the naming pattern.
* "counting this one too" and "not counting this one" are **different features**: `f.senders_to_cp_60m` vs
  `f.payers_60m`.
* "the number 1" → `1`; "the string \"7000\"" → `"7000"`. Use the type the text names, even when it can never match.
* "aged 60 or more" → `event.customer.age_band eq "60+"`, a string, not a number comparison.
* "one of an empty list of values, which is never true" → `in []`.
* "it is not the case that …" → `not` around exactly the group it is said over.
* `freeze` is only ever true on DECLINE rules.

## Adding cases

Hidden nights use **different wording**, so 20/20 here is a start, not proof. Add new phrasings, preferably
written by someone other than the parser's author:

1. Add `(text, rule(...))` entries to `CORPUS` in `tests/rule_corpus.py` (helpers `leaf()` and `rule()` are at the top).
2. Regenerate the JSON: `python3 scripts/translation_cases.py export tests/translation_cases.json`.

The grader reads `tests/rule_corpus.py` directly, so cases added only to the JSON file are not graded.

## Using your parser in the service

If the parser is in Python, expose one function: `parse(text: str) -> rule dict`. It should raise an exception
when it isn't sure. We can then plug it in as a fallback for when the LLM is slow or out of credit, or as a
cross-check against the LLM's translation.
