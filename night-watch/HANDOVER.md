# Night Watch: handover

*As of 10 Dec, 19:15.* **Submissions lock at 22:00 tonight.** No commits or redeploys are allowed after that.
The service must then stay up until **12 Dec, 22:00**.

## Where things stand

* The engine is built. It passes **Night 0 with 40/40 checks** (also with 25 nights running at once) and **26 unit tests**.
* **One untested piece:** turning the English rules into exact rules through the OpenAI API. There was no API key
  to test with. Most of the remaining marks depend on it (Facts & features 18 + Rule engine 14).
* Remaining work, in order:
  1. Get an API key and test the translation.
  2. Improve the prompt.
  3. Deploy.
  4. Make one decision the spec leaves open.
  5. Submit.

## Get running (about 5 minutes)

> The code currently lives on one laptop only. **First step: push `night-watch/` to a GitHub repo and share it.**

```bash
cd night-watch
uv venv --python 3.12 .venv                     # use 3.12; a 3.14 venv failed to install pip on one machine
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m pytest -q tests             # expect: 26 passed

.venv/bin/python -m uvicorn app.main:app --port 8000 --workers 1
# in another terminal (Night_Watch_Night_0.json comes from the contest zip):
python3 -I scripts/replay_night.py path/to/Night_Watch_Night_0.json --url http://127.0.0.1:8000   # expect 40/40
```

Without `OPENAI_API_KEY`, only rule texts already in `rule_cache.seed.json` compile; at the moment those are the
Night 0 texts. Every other rule then never matches.

## What to read in the PDFs

| If you work on | Read |
|---|---|
| Translation / prompt | Rule Language §1.4 (operators, missing values), §1.7 (how the desk speaks), §2 (keyword table) |
| Engine behaviour | Problem Statement §6 (how a night runs), §8 (response), §10 (decision pipeline) |
| Deploy | Problem Statement §5 (API), §12 (time limits) |

## Code map

| File | What it does | Change it when |
|---|---|---|
| `app/main.py` | HTTP, JSON parsing, session lookup | rarely |
| `app/validation.py` | 400 error codes | an error-code case looks wrong |
| `app/session.py` | One night: event ordering, gap timer, balances, the decision pipeline | rarely |
| `app/rules.py` | Operators; **how several matched rules become one decision** (see work item 3) | the spec decision |
| `app/features.py`, `app/facts.py` | Every fact and feature in the keyword table | you find a mismatch with the table |
| `app/compiler/prompt.py` | **The LLM prompt**: keyword table, wording conventions, worked examples | translations come out wrong |
| `app/compiler/compile.py` | Cache → outcome parser → LLM → checks → one retry | model or timeouts |
| `tests/rule_corpus.py` | 20 rule texts with expected translations | you add phrasings to test |
| `scripts/compile_check.py` | Scores the LLM against the corpus | — |
| `scripts/replay_night.py` | Replays a night file and grades it like the grader | — |

Markers in the code: 🔴 needs a human decision, 🟡 a judgement call already made.

## Work items

| # | Task | Done when | Suggested owner |
|---|---|---|---|
| 1 | 🔴 **API key and model.** `export OPENAI_API_KEY=...`, then run `.venv/bin/python scripts/compile_check.py --repeat 3`. Try `OPENAI_MODEL` options if accuracy or speed is poor. | Every corpus entry passes on all 3 repeats, and each compile takes ≤ 3 s | A |
| 2 | 🔴 **Corpus and prompt.** Check my 20 expected translations against the PDF. Add phrasings the desk could use (outcome first or last, two sentences, nested "either…or", "is none of", lists, undefined windows, typed values). Fix failures in `prompt.py`. | 40+ entries, all passing | A |
| 3 | 🔴 **Spec gap.** Decide how two matching rules without "stop" combine (see below). Ask the organizers if possible. | A decision is made and set | C |
| 4 | 🔴 **Deploy** (checklist below) | The public URL passes Night 0 with 40/40 | B |
| 5 | 🔴 **Submit:** base URL, GitHub repo (public or shared with the organizers), explanation video. Read the *Participant Guidelines* PDF; it isn't in our folder. | The form is in before 22:00 | B + C |
| 6 | 🟡 Review the judgement calls listed below | Agreed, or changed with tests updated | C |
| 7 | 🟡 Optional: write extra night files in the Night 0 format (verdicts, freezes, hold capacity, lost events) and replay them | — | anyone |

A three-person split: **A** takes items 1–2, the highest-value work. **B** takes deploy and submission. **C** takes the
spec decision, the review and the video.

### Item 2 in practice (translation)

* `compile_check.py` compares translations by meaning. Order inside all/any doesn't matter, nested groups of the
  same kind are flattened, and any fact name outside the keyword table counts as "undefined".
* Adding a test is one line in `tests/rule_corpus.py`: `(text, rule(when, decision, reason, freeze, stop))`.
* When a translation is wrong, add a *general* worked example to `EXAMPLES` in `prompt.py`, or add a sentence
  to the cardinal rules. Then rerun the whole corpus, so a fix for one rule doesn't break others.
* Try one rule by itself: `scripts/compile_check.py --text "If the amount is ..."`.
* The decision, reason, freeze and stop are read from the fixed outcome words in code; the LLM's answer for
  them is ignored when that parse is unambiguous. So the LLM only has to get the *condition* right.
* Time limits: compiling starts the moment a ruleset arrives, with a 7 s budget (`COMPILE_BUDGET_S`) and a 6 s
  limit per LLM call (`LLM_TIMEOUT_S`). There are at most 3 attempts within that budget, and rules compile in parallel.
* `rule_cache.seed.json` maps exact text to a compiled rule. Hidden nights use different texts, so it mainly
  helps tests.

### Item 3: the open spec question

Neither PDF says what happens when several rules without "stop" match with **different** decisions, or how
`reason_codes` are built from several matches. The current default:

* **decision:** the most severe matched decision wins (DECLINE > HOLD > APPROVE);
* **reason_codes:** reasons of all matched rules, in evaluation order, duplicates removed, and NONE dropped if
  another code is present.

Switch without code changes using the `DECISION_MODE` (`severity` / `first`), `REASONS_MODE` (`all` / `decisive`),
`REASONS_DEDUP` and `REASONS_DROP_NONE` environment variables. See `app/rules.py`.

### Item 4: deploy checklist

- [ ] **Exactly one instance, one worker.** All state is in memory, so never add workers or replicas.
- [ ] **Always on.** A free tier that sleeps after inactivity will time out during the 48 h. Options: Render (paid),
      Railway, Fly.io with `min_machines_running = 1`, or a small VPS. The `Dockerfile` and `Procfile` are ready.
- [ ] Public **HTTPS** base URL.
- [ ] Set `OPENAI_API_KEY` as a host secret. **Never commit it.** Optionally set `OPENAI_MODEL`.
- [ ] `curl https://<url>/health` returns `{"status":"ok"}`.
- [ ] `replay_night.py` against the public URL scores 40/40, and response times are well under 8 s.
- [ ] API credits are enough for 48 h. Rules are only compiled on `SESSION_START` / `RULES_UPDATE`, not per event.
- [ ] After 22:00, don't redeploy. A restart loses any night in progress.

## Judgement calls already made (🟡)

* **We never answer 422.** If a rule fails to compile, it keeps its previous translation (same rule id), or else
  never matches. We still answer ACK, because 422 is never the expected answer.
* **Duplicates** are compared ignoring `received_at`. Any other difference gives `409 PAYLOAD_MISMATCH`.
* **Gap timeout:** after 1.5 s, every missing seq below the lowest waiting event is given up together.
* **Extra input checks** that return `INVALID_FIELD`: negative day counts, `received_at` earlier than `ts`, an
  empty `session_id`, `seq` < 1.
* **`event.*` paths** that aren't in the keyword table (e.g. `event.ts`) count as missing.

## Ground rules (don't break these)

* **No fraud checks of our own**, however sensible. The spec says they make answers wrong.
* **Never compute a feature the table doesn't define.** An undefined window or a risk score must stay *missing*.
* **Order is by `seq`/`ts`, never by `received_at`.**
* **`facts` holds only built-in facts and `f.*` features that enabled rules read**, never `event.*` fields.
* After any change: `pytest` must pass, and the Night 0 replay must score 40/40.

## Before 22:00

- [ ] Code pushed; repo shared with the organizers
- [ ] Service deployed; `/health` OK; Night 0 replay 40/40 on the public URL
- [ ] `compile_check.py` passing with the chosen model; key set on the host
- [ ] Spec decision (item 3) made and set
- [ ] Form submitted: base URL, repo, video

More detail on the design is in `README.md`.
