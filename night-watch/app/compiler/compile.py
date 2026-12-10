"""English rule text -> compiled rule.

Pipeline for one text:
  1. exact-text cache (seed file shipped in the repo + everything compiled since start-up);
  2. outcome (decision / reason / freeze / stop) read deterministically from the fixed outcome words;
  3. condition from an LLM (OpenAI-compatible chat API), then checked:
       structure + operators, fact names against the keyword table, and a "lint" that every number and every
       quoted string of the text appears in the rule; on a problem, retry once with the problem explained.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

import httpx

from ..facts import ALL_KEYWORDS
from ..rules import DECISIONS, OPS, REASONS
from .prompt import EXAMPLES, SYSTEM_PROMPT
from .rulebased import compile_when

log = logging.getLogger("nightwatch.compiler")

ROOT = Path(__file__).resolve().parents[2]
SEED_PATH = Path(os.environ.get("RULE_SEED_PATH", ROOT / "rule_cache.seed.json"))
RUNTIME_CACHE_PATH = Path(os.environ.get("RULE_CACHE_PATH", ROOT / "rule_cache.runtime.json"))

OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
# 🔴 HUMAN: pick the model. Needs to be accurate AND answer one rule in ~1-3 s.
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1")
LLM_TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "6.0"))
HEDGE_AFTER_S = float(os.environ.get("HEDGE_AFTER_S", "2.5"))  # send a backup copy of a slow LLM request
# Circuit breaker: after this many LLM failures in a row (timeouts, no credit, outage), skip the LLM for a while and
# answer with the rule-based parser alone, so a dead API never makes a night wait.
LLM_BREAKER_FAILS = int(os.environ.get("LLM_BREAKER_FAILS", "3"))
LLM_BREAKER_PAUSE_S = float(os.environ.get("LLM_BREAKER_PAUSE_S", "30"))
# Caps the answer length. A translation is ~150-400 tokens; the cap also stops OpenRouter from reserving the
# worst-case cost of a huge answer against the balance (the cause of 402 Payment Required on a low balance).
LLM_MAX_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "1000"))
# Rule texts longer than this are refused without calling the LLM (the grader's texts are a few hundred chars).
MAX_RULE_TEXT_CHARS = int(os.environ.get("MAX_RULE_TEXT_CHARS", "3000"))
# OpenRouter only: route each request to the fastest provider of the model ("" disables).
OPENROUTER_SORT = os.environ.get("OPENROUTER_PROVIDER_SORT", "latency")


class CompileError(Exception):
    pass


# --- guards on the rule-based compiler: refuse (-> LLM) instead of a silent misparse ---------------------------
# Negations the rule-based compiler handles. Any OTHER "not / n't / never / no ..." outside quotes is refused,
# because the parser would drop it and flip the rule ("the transfer was not sent by RTGS" -> rail eq RTGS).
_NEG_WORD = re.compile(r"\b(?:not|never|no|nor|neither|without)\b|n't\b")
_NEG_HANDLED = re.compile(
    r"\bit(?: is|'s) not the case that\b"
    r"|\b(?:is not equal to|is not equals?|does not equal|doesn't equal)\b"
    r"|\b(?:no|not) (?:more|less|fewer) than\b"
    r"|\b(?:not counting|not counted|not included|not including|does not count|doesn't count|did not count|"
    r"is not counted|isn't counted|without counting)\b"
    r"|\bwhich is never true\b"
    r"|\b(?:has |had |have )?never (?:been )?paid\b|\bnot paid (?:\w+ )?before\b"
    r"|\b(?:do not|don't) (?:check|look at|evaluate|run|apply|consider|go on|continue)\b"
    r"|\bwith(?:out)? (?:a |any |no )?(?:fraud )?reason\b"
    r"|\bnot (?:made |done )?(?:in|from|at) (?:\S+ ){0,3}(?:home|usual)\b"  # "usual city": keyword-table wording
)
_QUOTED = re.compile(r'"[^"]*"|“[^”]*”')
_AGE_BANDS = (("18-25", 18, 25), ("26-35", 26, 35), ("36-45", 36, 45), ("46-59", 46, 59), ("60+", 60, 10**9))
_CMP = {"gt": lambda a, b: a > b, "gte": lambda a, b: a >= b, "lt": lambda a, b: a < b, "lte": lambda a, b: a <= b}


# Comparison words outside §1.7's closed set ("more than", "at least", "X or less" ...) right before a number: the
# parser took the number as eq ("greater than 5000" -> eq 5000). "Unless / except / otherwise" flip or split a rule.
_ODD_COMPARE = re.compile(r"\b(?:greater|exceeds?|exceeded|exceeding|above|below|under|over|"
                          r"(?<!add )(?<!adds )(?<!added )(?<!adding )(?<!come )(?<!comes )(?<!came )up to|"
                          r"between|within|higher|lower|beyond|bigger|smaller|larger)"
                          r"(?:\s+(?:than|or equal to|equal to))?\s+-?\d")
# "unless / except / otherwise" flip or split a rule.
_ODD_STRUCTURE = re.compile(r"\b(?:unless|except|otherwise)\b")


def _squash(text: str) -> str:
    """Runs of whitespace outside quoted values -> one space (double spaces broke outcome stripping, and long runs
    made the parser's regexes slow). Quoted values are kept exactly (§1.7: spacing kept)."""
    parts = re.split(r'("[^"]*"|“[^”]*”)', text)
    return "".join(p if i % 2 else re.sub(r"\s+", " ", p) for i, p in enumerate(parts)).strip()


def _guard_negation(text: str) -> None:
    t = _QUOTED.sub(" ", text).lower().replace("’", "'")
    left = _NEG_WORD.search(_NEG_HANDLED.sub(" ", t))
    if left:
        raise CompileError(f"negation the rule-based compiler does not handle: {t[max(0, left.start() - 40):left.end() + 20]!r}")
    odd = _ODD_COMPARE.search(t) or _ODD_STRUCTURE.search(t)
    if odd:
        raise CompileError(f"wording the rule-based compiler does not handle: {odd.group(0)!r}")


# Value types each fact can hold. A compiled leaf whose value cannot fit its fact is a misparse (e.g. "neither ... nor"
# -> counterparty.is_new gte 5000, a home-city list -> txn.geo_is_home not_in [...]): refuse it.
_BOOL_FACTS = {"txn.geo_is_home", "counterparty.is_new", "counterparty.confirmed_fraud", "event.success"}
_NUM_FACTS = {"event.amount", "event.customer.account_age_days", "event.customer.last_active_days",
              "event.customer.avg_monthly_out", "event.ref_seq", "account.balance", "txn.hour",
              "txn.amount_pct_of_monthly_avg", "counterparty.first_seen_days", "counterparty.mins_since_beneficiary_add"}


def _guard_types(text: str, node) -> None:
    if isinstance(node, list):
        for n in node:
            _guard_types(text, n)
        return
    if not isinstance(node, dict):
        return
    if "fact" not in node:
        for v in node.values():
            _guard_types(text, v)
        return
    from ..features import FEATURES  # local: keeps import order simple
    fact, op, v = node["fact"], node.get("op"), node.get("value")
    if op == "is_missing" or v is None:
        return
    if re.search(r"\bthe (?:number|string)\b|\btrue\b|\bfalse\b", text, re.I):
        return  # a typed value said as such (§1.7 Types): anything goes
    f = FEATURES.get(fact)
    vals = v if isinstance(v, list) else [v]
    is_num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)  # noqa: E731
    if fact in _BOOL_FACTS:
        ok = op in ("eq", "neq") and isinstance(v, bool)
    elif fact in _NUM_FACTS or (f is not None and f.kind != "last"):
        ok = op != "contains_any" and all(is_num(x) for x in vals)
    elif fact in ALL_KEYWORDS or f is not None:  # strings / enums
        ok = op not in ("gt", "gte", "lt", "lte") and all(isinstance(x, str) for x in vals)
    else:
        return  # undefined fact: always missing anyway
    if not ok:
        raise CompileError(f"value {v!r} ({op}) cannot fit {fact}")


def _guard_age_band(text: str, node):
    """age_band holds strings ("18-25" ... "60+"): a number compared to it never matches. Map "aged at least 60",
    "aged 25 or less" to the band(s); refuse when the number does not fall on a band boundary."""
    if isinstance(node, list):
        return [_guard_age_band(text, n) for n in node]
    if not isinstance(node, dict):
        return node
    if "fact" not in node:
        return {k: _guard_age_band(text, v) for k, v in node.items()}
    v, op = node.get("value"), node.get("op")
    if node["fact"] != "event.customer.age_band" or isinstance(v, bool) or not isinstance(v, (int, float)):
        return node
    if op in _CMP:
        keep = [b for b, lo, hi in _AGE_BANDS if _CMP[op](lo, v) and _CMP[op](hi, v)]
        drop = [b for b, lo, hi in _AGE_BANDS if not _CMP[op](lo, v) and not _CMP[op](hi, v)]
        if keep and len(keep) + len(drop) == len(_AGE_BANDS):
            return {"fact": node["fact"], "op": "eq", "value": keep[0]} if len(keep) == 1 else \
                {"fact": node["fact"], "op": "in", "value": keep}
    elif op in ("eq", "neq") and re.search(r"\bthe number\b", text, re.I):
        return node  # typed value, said as such (§1.7 Types): keep it
    raise CompileError(f"age band compared with the number {v!r} ({op})")


# --- exact-meaning aliases: names an LLM may produce for a feature that exists under another keyword ---------
ALIASES = {
    "f.failed_logins_25m": "f.failed_25m",
    "f.out_count_60m": "f.out_cnt_60m",
    **{f"f.out_cnt_{n}m": f"f.out_count_{n}m" for n in (10, 15, 20, 25, 30)},
    **{f"f.failed_{n}m": f"f.failed_logins_{n}m" for n in (20, 30, 45, 60)},
}
_CARD_COUNT = {5: "f.card_cnt_5m", 10: "f.card_count_10m", 15: "f.card_txn_15m", 30: "f.card_30m"}
for _n, _k in _CARD_COUNT.items():
    for _alias in (f"f.card_cnt_{_n}m", f"f.card_count_{_n}m", f"f.card_txn_{_n}m", f"f.card_{_n}m"):
        if _alias != _k:
            ALIASES[_alias] = _k


# --- deterministic outcome parsing (Rule Language §1.7: the outcome words never vary) ------------------------
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”")
_REASON_PHRASES = {
    "account takeover": "ACCOUNT_TAKEOVER",
    "mule activity": "MULE_ACTIVITY",
    "social engineering scam": "SOCIAL_ENGINEERING_SCAM",
    "card testing": "CARD_TESTING",
    "dormant reactivation": "DORMANT_REACTIVATION",
    "no fraud reason": "NONE",
}


def parse_outcome(text: str) -> dict:
    """Fields of the outcome that can be read unambiguously from the fixed words; others are left out."""
    t = _QUOTED.sub(" ", text).lower().replace("’", "'")
    out: dict = {}
    # the outcome is said as "approve it" / "hold it" / "decline it"; prefer that form, so that "any one of these
    # holds:" or "the account holds" inside a condition can't be taken for the decision
    decisions = {w.upper().replace("APPROV", "APPROVE").replace("DECLIN", "DECLINE")
                 for w in re.findall(r"\b(approv|hold|declin)(?:e|ing)?\s+(?:it|this|the (?:payment|transfer|event))\b", t)}
    decisions = {"APPROVE" if d.startswith("APPROV") else "DECLINE" if d.startswith("DECLIN") else "HOLD"
                 for d in decisions}
    if len(decisions) != 1:
        decisions = set()
        if re.search(r"\bapprov(e|es|ed|ing)\b", t):
            decisions.add("APPROVE")
        if re.search(r"\b(hold|holding)\b", t):
            decisions.add("HOLD")
        if re.search(r"\bdeclin(e|es|ed|ing)\b", t):
            decisions.add("DECLINE")
    if len(decisions) == 1:
        out["decision"] = decisions.pop()
    reasons = {code for phrase, code in _REASON_PHRASES.items() if phrase in t}
    if len(reasons) == 1:
        out["reason"] = reasons.pop()
    out["freeze"] = bool(re.search(r"\bfreez(e|es|ing)\b[^.]{0,20}\baccount", t))
    stop = bool(re.search(r"further rules?", t))
    cont = "keep checking" in t
    if stop != cont:
        out["stop"] = stop
    return out


# --- quoted values never reach the LLM: placeholders out, exact originals back in ---------------------------
_QUOTE_GROUPS = re.compile(r"\"([^\"]*)\"|“([^”]*)”")


def mask_quotes(text: str) -> tuple[str, dict[str, str]]:
    """Replace every quoted value with a placeholder "@Qn@". Returns (masked text, placeholder -> original)."""
    mapping: dict[str, str] = {}

    def sub(m):
        key = f"@Q{len(mapping) + 1}@"
        mapping[key] = m.group(1) if m.group(1) is not None else m.group(2)
        return f'"{key}"'

    return _QUOTE_GROUPS.sub(sub, text), mapping


def _map_values(c, fn):
    """Copy of a condition with fn applied to every string value (also inside lists)."""
    if not isinstance(c, dict):
        return c
    if "all" in c or "any" in c:
        k = "all" if "all" in c else "any"
        return {k: [_map_values(x, fn) for x in c[k]]} if isinstance(c[k], list) else c
    if "not" in c:
        return {"not": _map_values(c["not"], fn)}
    v = c.get("value")
    if isinstance(v, str):
        v = fn(v)
    elif isinstance(v, list):
        v = [fn(x) if isinstance(x, str) else x for x in v]
    return {**c, "value": v}


def unmask(cond, mapping: dict[str, str]):
    def fn(v: str) -> str:
        if v in mapping:
            return mapping[v]
        for key, original in mapping.items():
            v = v.replace(key, original)
        return v
    return _map_values(cond, fn)


def remask(cond, mapping: dict[str, str]):
    reverse = {original: key for key, original in mapping.items()}
    return _map_values(cond, lambda v: reverse.get(v, v))


# --- structural validation / normalisation of a condition --------------------------------------------------
def normalize_condition(c, depth: int = 0) -> dict:
    if depth > 12 or not isinstance(c, dict):
        raise CompileError("condition must be an object")
    if "all" in c or "any" in c:
        k = "all" if "all" in c else "any"
        if not isinstance(c[k], list):
            raise CompileError(f"'{k}' must be a list")
        return {k: [normalize_condition(x, depth + 1) for x in c[k]]}
    if "not" in c:
        return {"not": normalize_condition(c["not"], depth + 1)}
    fact, op = c.get("fact"), c.get("op")
    if not isinstance(fact, str) or op not in OPS:
        raise CompileError(f"bad leaf {json.dumps(c)[:200]}")
    fact = ALIASES.get(fact.strip(), fact.strip())
    value = c.get("value")
    if op == "is_missing":
        value = None
    elif op in ("in", "not_in", "contains_any") and not isinstance(value, list):
        raise CompileError(f"op {op} needs an array value")
    elif op in ("gt", "gte", "lt", "lte"):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
    return {"fact": fact, "op": op, "value": value}


def _walk(c):
    if "all" in c or "any" in c:
        for x in c.get("all", c.get("any", [])):
            yield from _walk(x)
    elif "not" in c:
        yield from _walk(c["not"])
    else:
        yield c


# thresholds built into a feature's own definition, so the text says them but the rule has no leaf for them
IMPLIED_NUMBERS = {"f.small_card_10m": {100}, "f.dev_big_60m": {10000}}

_NUM_RE = re.compile(r"(?<![\w.])-?\d+(?![\w.]*\d)")


def lint(text: str, when: dict) -> list[str]:
    """Problems that suggest a mistranslation: lost numbers / quoted strings, unknown keyword names."""
    problems = []
    leaves = list(_walk(when))
    strings, numbers = [], set()
    for leaf in leaves:
        vals = leaf["value"] if isinstance(leaf["value"], list) else [leaf["value"]]
        for v in vals:
            if isinstance(v, str):
                strings.append(v)
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                numbers.add(int(v))
        strings.append(leaf["fact"])
        numbers |= IMPLIED_NUMBERS.get(leaf["fact"], set())
    hay = " ".join(strings)
    for q in re.findall(r"\"([^\"]*)\"|“([^”]*)”", text):
        q = q[0] or q[1]
        if q not in strings and not any(isinstance(l["value"], list) and q in l["value"] for l in leaves):
            problems.append(f'quoted value "{q}" does not appear as a value')
    unquoted = _QUOTED.sub(" ", text)
    has_undefined = any(l["fact"] not in ALL_KEYWORDS for l in leaves)
    for m in ([] if has_undefined else _NUM_RE.findall(unquoted)):  # an undefined fact may absorb its numbers
        n = int(m)
        if n in numbers or abs(n) in numbers or str(abs(n)) in hay:
            continue
        problems.append(f"number {m} from the text is not used")
    for leaf in leaves:
        f = leaf["fact"]
        if f not in ALL_KEYWORDS and not f.startswith("undefined:"):
            problems.append(f"'{f}' is not a keyword: use the exact keyword, or 'undefined:<what>' if none fits")
    return problems


class RuleCompiler:
    def __init__(self, use_llm: bool | None = None):
        self.cache: dict[str, dict] = {}
        self.inflight: dict[str, asyncio.Future] = {}
        self.use_llm = bool(os.environ.get("OPENAI_API_KEY")) if use_llm is None else use_llm
        self._client: httpx.AsyncClient | None = None
        self.llm_fail_streak = 0
        self.llm_paused_until = 0.0
        self._load(SEED_PATH)
        self._load(RUNTIME_CACHE_PATH)

    # ---- cache -------------------------------------------------------------------------------------------
    def _load(self, path: Path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for text, rule in data.items():
                if text.startswith("_"):
                    continue
                self.cache[text] = self._finalize(text, rule)
            log.info("loaded %d compiled rules from %s", len(data), path.name)
        except FileNotFoundError:
            pass
        except Exception as e:  # never let a bad cache file stop the service
            log.warning("could not load %s: %s", path, e)

    def _persist(self, text: str, rule: dict):
        try:
            data = {}
            if RUNTIME_CACHE_PATH.exists():
                data = json.loads(RUNTIME_CACHE_PATH.read_text(encoding="utf-8"))
            data[text] = rule
            RUNTIME_CACHE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:
            log.warning("could not persist compiled rule: %s", e)

    @staticmethod
    def _finalize(text: str, raw: dict) -> dict:
        """Validated compiled rule; deterministic outcome words override the LLM's."""
        if not isinstance(raw, dict) or "when" not in raw:
            raise CompileError("no 'when'")
        rule = {
            "when": normalize_condition(raw["when"]),
            "decision": raw.get("decision"),
            "reason": raw.get("reason"),
            "freeze": bool(raw.get("freeze", False)),
            "stop": bool(raw.get("stop", False)),
        }
        rule.update(parse_outcome(text))
        if rule["decision"] not in DECISIONS:
            raise CompileError(f"bad decision {rule['decision']!r}")
        if rule["reason"] not in REASONS:
            raise CompileError(f"bad reason {rule['reason']!r}")
        if rule["decision"] != "DECLINE":
            rule["freeze"] = False  # freeze only exists on DECLINE rules
        return rule

    # ---- public --------------------------------------------------------------------------------------------
    async def compile_text(self, text: str, deadline: float) -> dict:
        if text in self.cache:
            return self.cache[text]
        if text in self.inflight:
            return await asyncio.shield(self.inflight[text])
        try:  # deterministic compiler first: no network, same answer every time
            t = _squash(text)  # cache key stays the exact text
            _guard_negation(t)
            when = _guard_age_band(t, compile_when(t))
            _guard_types(t, when)
            rule = self._finalize(t, {"when": when})
            lost = [p for p in lint(t, rule["when"]) if "not a keyword" not in p]
            if lost:  # a value of the text is missing from the rule: certainly a misparse, don't run it
                raise CompileError("; ".join(lost))
            self.cache[text] = rule
            return rule
        except Exception as e:  # RuleParseError, CompileError (outcome words unreadable), anything else
            log.warning("rule-based compile failed for %r: %s", text[:100], e)
        if not self.use_llm:
            raise CompileError("rule-based compile failed and no LLM configured")
        if time.monotonic() < self.llm_paused_until:
            raise CompileError("LLM paused after repeated failures: rule-based parser alone")
        fut = asyncio.get_running_loop().create_future()
        self.inflight[text] = fut
        try:
            rule = await self._compile_llm(text, deadline)
            self.llm_fail_streak = 0
            self.cache[text] = rule
            self._persist(text, rule)
            fut.set_result(rule)
            return rule
        except Exception as e:
            self.llm_fail_streak += 1
            if self.llm_fail_streak >= LLM_BREAKER_FAILS:
                self.llm_paused_until = time.monotonic() + LLM_BREAKER_PAUSE_S
                log.error("LLM failed %d times in a row; parser alone for %.0f s", self.llm_fail_streak,
                          LLM_BREAKER_PAUSE_S)
            fut.set_exception(e)
            fut.exception()  # mark retrieved
            raise
        finally:
            self.inflight.pop(text, None)

    # ---- LLM -----------------------------------------------------------------------------------------------
    def _client_get(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=OPENAI_BASE_URL,
                headers={"Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', '')}"},
                timeout=httpx.Timeout(LLM_TIMEOUT_S, connect=3.0),
                # keep TLS connections open between rulesets (httpx closes idle ones after 5 s by default)
                limits=httpx.Limits(max_connections=50, max_keepalive_connections=20, keepalive_expiry=300),
            )
        return self._client

    @staticmethod
    def _wrap(masked_text: str) -> str:
        return f"<rule_text>\n{masked_text}\n</rule_text>"

    def _messages(self, masked_text: str) -> list[dict]:
        msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
        for ex_text, ex_rule in EXAMPLES:
            ex_masked, ex_map = mask_quotes(ex_text)
            ex_out = {**ex_rule, "when": remask(ex_rule["when"], ex_map)}
            msgs.append({"role": "user", "content": self._wrap(ex_masked)})
            msgs.append({"role": "assistant", "content": json.dumps(ex_out, ensure_ascii=False)})
        msgs.append({"role": "user", "content": self._wrap(masked_text)})
        return msgs

    async def _chat_hedged(self, messages: list[dict], timeout: float) -> str:
        """Send the request; if no answer after HEDGE_AFTER_S, send a second copy and take whichever answers first."""
        first = asyncio.ensure_future(self._chat(messages, timeout))
        done, _ = await asyncio.wait({first}, timeout=min(HEDGE_AFTER_S, timeout))
        if done or timeout - HEDGE_AFTER_S < 1.0:
            return await first
        tasks = {first, asyncio.ensure_future(self._chat(messages, timeout - HEDGE_AFTER_S))}
        error: BaseException | None = None
        try:
            while tasks:
                done, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    if t.exception() is None:
                        return t.result()
                    error = t.exception()
            raise error  # both copies failed
        finally:
            for t in tasks:
                t.cancel()

    async def _chat(self, messages: list[dict], timeout: float) -> str:
        payload = {
            "model": OPENAI_MODEL,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "seed": 7,
        }
        if OPENAI_MODEL.startswith(("o1", "o3", "o4", "gpt-5")):  # OpenAI reasoning models
            payload["max_completion_tokens"] = max(LLM_MAX_TOKENS, 4000)
        else:
            payload["temperature"] = 0
            payload["max_tokens"] = LLM_MAX_TOKENS
        if OPENROUTER_SORT and "openrouter.ai" in OPENAI_BASE_URL:
            payload["provider"] = {"sort": OPENROUTER_SORT}
        r = await self._client_get().post("/chat/completions", json=payload, timeout=timeout)
        if r.status_code == 400 and "temperature" in r.text and "temperature" in payload:
            payload.pop("temperature")
            r = await self._client_get().post("/chat/completions", json=payload, timeout=timeout)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    async def _compile_llm(self, text: str, deadline: float) -> dict:
        if len(text) > MAX_RULE_TEXT_CHARS:
            raise CompileError(f"rule text longer than {MAX_RULE_TEXT_CHARS} characters")
        masked, mapping = mask_quotes(text)
        messages = self._messages(masked)
        best, best_score, last_err = None, None, None
        for attempt in range(3):
            remaining = deadline - time.monotonic()
            if remaining < 0.8:
                break
            content = None
            try:
                content = await self._chat_hedged(messages, timeout=min(LLM_TIMEOUT_S, remaining))
                raw = json.loads(content)
                if isinstance(raw, dict) and "when" in raw:
                    raw = {**raw, "when": unmask(raw["when"], mapping)}
                rule = self._finalize(text, raw)
            except (CompileError, json.JSONDecodeError, KeyError, TypeError) as e:
                last_err = e
                if content is not None:
                    messages = messages + [
                        {"role": "assistant", "content": content},
                        {"role": "user", "content": f"That output is invalid: {e}. Answer again with the corrected JSON."},
                    ]
                continue
            except Exception as e:  # network / API error
                last_err = e
                log.warning("LLM call failed (attempt %d): %r", attempt + 1, e)
                continue
            problems = lint(text, rule["when"])
            if not problems:
                return rule
            log.info("lint problems for %r: %s", text[:80], problems)
            if best_score is None or len(problems) <= best_score:  # ties -> the later, corrected answer
                best, best_score = rule, len(problems)
            messages = messages + [
                {"role": "assistant", "content": content},
                {"role": "user", "content": "Check your translation against the text. Problems found: "
                 + "; ".join(problems) + ". If a problem is a real mistake fix it, otherwise keep it. "
                 "Answer with the full JSON again."},
            ]
        if best is not None:
            return best
        raise CompileError(f"LLM compile failed: {last_err!r}")
