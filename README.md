# Night Watch: Byte City AI Hackathon, Mission 01 (RUET CSE Fest 2K27)

Night Watch is an HTTP service that receives every event of a simulated banking night and returns one correct
decision for each event. Events can arrive out of order, duplicated or missing. The bank's fraud rules arrive
as spoken English, and the service compiles them into rules it can run while the night goes on.

* `GET /health` returns `{"status":"ok"}`
* `POST /decide` takes one event and returns one decision: `APPROVE`, `HOLD`, `DECLINE` or `ACK`, with the
  reason codes, matched rules, actions and balance.

The live URL and the deployed commit are the ones given in the submission form.

## Repository layout

| Path | Contents |
| --- | --- |
| [`night-watch/`](night-watch/) | The service: code, tests, test tools and the detailed [README](night-watch/README.md) |
| `night-watch/app/` | The service code: HTTP layer, per-night state and ordering, ledger, features, rule engine |
| `night-watch/app/compiler/` | English → rule: the rule-based parser (`rulebased.py`), its guards and the LLM fallback (`compile.py`) |
| `night-watch/tests/`, `night-watch/stress/` | Unit and integration tests, parser fuzzing and audits, robustness tests |
| `night-watch/scripts/` | Night replay against a running server, LLM accuracy check |
| `problems/` | The organisers' problem statement, rule language and Night 0 file |
| `Byte City - AI Hackathon RuleBook.pdf` | The hackathon rulebook |

## Setup and run

You need Python 3.12 and [uv](https://docs.astral.sh/uv/). Plain `python -m venv` with `pip install -r
requirements-dev.txt` also works.

```bash
cd night-watch
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --port 8000 --workers 1
curl http://127.0.0.1:8000/health
```

The LLM fallback is optional. To turn it on, set these environment variables, or put them in
`night-watch/.env`, which is gitignored:

```text
OPENAI_BASE_URL=https://openrouter.ai/api/v1
OPENAI_MODEL=deepseek/deepseek-v4.1-flash-1017
OPENAI_API_KEY=<your OpenRouter key>
```

Without a key, the rule-based parser translates every rule text it can, and a text it refuses never matches.

## Deploy

Build the `night-watch/Dockerfile`, or use the `Procfile`. On Render, for example:

* New Web Service from this repository, Root Directory `night-watch`, Language Docker.
* Set the three `OPENAI_*` variables above. The platform provides `PORT`.
* Run **one** instance with **one** worker, always on. All of a night's state lives in the memory of that
  process.

## Test

```bash
cd night-watch
.venv/bin/python -m pytest -q tests stress/test_engine_stress.py stress/test_parser_guards.py   # 415 tests
python3 -I scripts/replay_night.py ../problems/Night_Watch_Night_0.json --url http://127.0.0.1:8000
.venv/bin/python stress/robustness.py --url http://127.0.0.1:8000   # black-box attack on a running server
.venv/bin/python stress/paraphrase_fuzz.py                          # parser: rewordings that keep the meaning
.venv/bin/python stress/audit/mutate.py                             # parser: changes that alter the meaning
```

Latest results:

| Check | Result |
| --- | --- |
| Tests | 415 passed |
| Night 0 replay | 40/40 checks, also with 40 nights at once, shuffled, with duplicates |
| Rule-based parser | 255/255 known-answer texts; 1474/1474 reworded variants; 1390 meaning-changing mutations with 0 wrong |
| LLM fallback | 21/21 test corpus |
| Robustness | 0 failures: lost events, races, 2000 corrupted events, raw HTTP abuse, 3000 sessions |

## How it works

* **Ordering.** The events of a night are processed strictly in `seq` order, one at a time, in a single asyncio
  process. An early event waits for the missing ones. A missing event is given up after `gap_timeout_ms`.
  Duplicates repeat the first answer. Conflicting copies get `409`.
* **Decisions.** Each money event goes through the same steps: money in, frozen account, funds, rules, hold
  capacity per hour, freeze, then the balance is updated. The strictest matching rule wins (DECLINE > HOLD >
  APPROVE).
* **English → rule, accuracy first.** For each rule text, in order:
  1. A cache of exact texts already translated.
  2. A hand-written **rule-based parser** (no AI). Guards refuse any parse that could be wrong, such as an
     unhandled negation, "unless" or a value lost from the text, rather than guessing.
  3. Only for a text the parser refuses, an **LLM** translates the condition. Its output is checked in the same
     way.
  4. If none of these succeeds, the rule never matches, and background retries keep trying.

  A money event waits at most 6 s for its rules, then decides with what is ready. That keeps every answer
  inside the grader's 8 s limit.

More detail, and the judgement calls and organizer clarifications we followed, are in
[`night-watch/README.md`](night-watch/README.md).

## Tech stack

* **Language and runtime:** Python 3.12, one asyncio process. All state is in memory; there is no database.
* **Framework and server:** Starlette and uvicorn.
* **HTTP client:** httpx, for the LLM API.
* **Tests:** pytest.
* **Deployment:** Docker (`night-watch/Dockerfile`), hosted on Render.

## AI models and tools used

* **In the running service:** **DeepSeek V4.1 Flash** (`deepseek/deepseek-v4.1-flash-1017`) through
  **OpenRouter**, an OpenAI-compatible API.
  * It is used only for rule texts that the rule-based parser refuses.
  * It translates only a rule's condition.
  * Code reads the outcome words, checks the LLM's output, and does everything else: ordering, balances,
    features and decisions.
* **AI coding assistant:** **Claude Code** (Anthropic). The team used it to write code, tests, test corpora and
  documentation. Every team member reviewed the code and can explain it.

## Credits

* [Starlette](https://www.starlette.io/) (BSD-3), [uvicorn](https://www.uvicorn.org/) (BSD-3),
  [httpx](https://www.python-httpx.org/) (BSD-3), [pytest](https://pytest.org/) (MIT).
* [OpenRouter](https://openrouter.ai/) and the DeepSeek V4.1 Flash model, for the LLM fallback.
* [uv](https://docs.astral.sh/uv/) for environments, and [Render](https://render.com/) for hosting.
* The organisers of the Byte City AI Hackathon, RUET CSE Fest 2K27, wrote the problem statement, the rule
  language and the Night 0 file in `problems/`.
  * The worked examples in `night-watch/app/compiler/prompt.py` and the translations in
    `night-watch/rule_cache.seed.json` come from the Night 0 rules and the compiled forms in the organisers'
    *Night Watch Rule Language* §1.7.
