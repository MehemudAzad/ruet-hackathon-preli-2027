"""Deterministic English -> rule compiler (no LLM). Rule Language §1.7 conventions make this possible:

* the outcome words are fixed (parsed by compile.parse_outcome);
* comparisons use a closed set of phrases ("X or more", "at least X", "is not equal to", "is one of these:" ...);
* grouping is always explicit ("both ... and", "either ... or", "all of these:", "it is not the case that");
* numbers are digits, open text values are in double quotes.

A history feature is identified by its *signature* (what is aggregated, which event types, key, window, whether
the current event counts, filter) and matched against app.features.FEATURES, so a combination the keyword table
does not define comes out as an undefined (always missing) fact, exactly as §1.6 item 5 requires.

compile_condition(text) -> condition dict, or raises RuleParseError.
"""
from __future__ import annotations

import re

from .. import features as _F
from ..features import FEATURES

OUT4 = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})


class RuleParseError(Exception):
    pass


# ----------------------------------------------------------------------------------------------- lexicon
KIND_WORDS = [  # (regex, event type); plural / verb forms included
    (r"mfs cash[- ]?outs?|cash[- ]?outs?", "MFS_CASHOUT"),
    (r"card payments?|card transactions?", "CARD_TXN"),
    (r"bill payments?|bills", "BILL_PAY"),
    (r"(?:made |making )?transfers?", "TRANSFER"),
    (r"logged in|log[- ]?ins?|logins?", "LOGIN"),
    (r"sim swaps?", "SIM_SWAP"),
    (r"device changes?", "DEVICE_CHANGE"),
    (r"password resets?", "PASSWORD_RESET"),
    (r"beneficiary adds?", "BENEFICIARY_ADD"),
    (r"salary credits?", "SALARY_CREDIT"),
    (r"incoming remittances?|remittances?", "REMITTANCE_IN"),
]
_KIND_ALT = "|".join(f"(?:{r})" for r, _ in KIND_WORDS)
_KIND_RE = re.compile(rf"\b(?:{_KIND_ALT})\b", re.I)
_ART = r"(?:(?:a|an|the|made|made a|made an)\s+)?"
_SEP = r"(?:\s*,\s*(?:or\s+|and\s+)?|\s+or\s+|\s+and\s+)"
_KIND_LIST_RE = re.compile(rf"\b(?:{_KIND_ALT})(?:{_SEP}{_ART}(?:{_KIND_ALT}))+\b", re.I)


def kinds_in(s: str) -> list[str]:
    out = []
    for m in _KIND_RE.finditer(s):
        w = m.group(0).lower()
        for r, k in KIND_WORDS:
            if re.fullmatch(r, w, re.I):
                if k not in out:
                    out.append(k)
                break
    return out


SEGMENTS = {"student": "STUDENT", "students": "STUDENT", "salaried": "SALARIED", "business": "BUSINESS",
            "elderly": "ELDERLY", "expat family": "EXPAT_FAMILY", "expat_family": "EXPAT_FAMILY",
            "general": "GENERAL"}
RAILS = {"npsb": "NPSB", "beftn": "BEFTN", "rtgs": "RTGS", "internal": "INTERNAL"}
ENTRY = {"online": "ONLINE", "pos": "POS", "point of sale": "POS", "point-of-sale": "POS"}
VERDICTS = {"fraud": "FRAUD", "legit": "LEGIT", "legitimate": "LEGIT"}
TYPE_NAMES = {"ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE", "LOGIN", "MFS_CASHOUT",
              "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT", "SESSION_END", "SESSION_START",
              "SIM_SWAP", "TRANSFER"}
ENUM_WORDS = {"NPSB", "BEFTN", "RTGS", "INTERNAL", "STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY",
              "GENERAL", "ONLINE", "POS", "FRAUD", "LEGIT"} | TYPE_NAMES

# enum values said in plain lower-case words inside a list ("is one of these: student, expat family")
_ENUM_PLAIN = (r"expat famil(?:y|ies)|students?|salaried|business|elderly|general|npsb|beftn|rtgs|internal|online|"
               r"point of sale|pos|fraud|legit")
UNIT = r"(?:\s+(?:taka|tk|minutes?|mins?|days?|percent|%|times|hours?|ago))*"
NUM = r"(-?\d+)"


# ----------------------------------------------------------------------------------------------- lexer
class Lexer:
    """Masks every multi-word unit that contains a connector word or a comma, so structure can be parsed."""

    def __init__(self, text: str):
        self.store: list = []
        self.text = text

    def tok(self, kind: str, payload=None) -> str:
        self.store.append(payload)
        return f" ⟦{kind} {len(self.store) - 1}⟧ "

    def run(self) -> str:
        s = self.text
        s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
        # quoted strings, exactly
        s = re.sub(r'"([^"]*)"', lambda m: self.tok("Q", m.group(1)), s)
        S = lambda pat, rep, flags=re.I: re.sub(pat, rep, s, flags=flags)  # noqa: E731
        s = S(r"\bthe string\s+⟦Q (\d+)⟧", lambda m: f" ⟦STR {m.group(1)}⟧ ")
        s = S(r"\bthe number\s+" + NUM, lambda m: self.tok("NUM", int(m.group(1))))
        # filler
        s = S(r"\b(?:city or district|district or city|town or city|city or town)\b", "city")
        s = S(r"(?:(?<=[:;,])|^)\s*(?:first|second|third|fourth|fifth|sixth|firstly|secondly|thirdly|lastly|finally|"
              r"and finally|and lastly)\s*,", " ")
        s = S(r"\b(?:and\s+)?on top of (?:both|all|each|either) of (?:those|these|them)\b,?", " ")
        s = S(r"\bon top of that\b,?", " ")
        # include / exclude the current event
        this = (r"(?:this|the current|the present)\s+(?:one|event|transfer|payment|card payment|bill payment|"
                r"(?:mfs )?cash[- ]?out|login|outgoing payment)(?:\s+itself)?")
        pre = r",?\s*(?:(?:again|also|but|and|with|where|while)\s+)*"
        tail = r"(?:\s+(?:again|too|as well|also|either way|in either case))*(?:\s+if it qualifies)?\s*,?"
        exc_w = r"(?:not counting|not counted|not included|not including|excluded|excluding|left out|does not count|" \
                r"doesn't count|did not count|is not counted|isn't counted|without counting)"
        inc_w = r"(?:counting|counted|included|including|counts|also counts|is counted|is included)"
        s = S(rf"{pre}{exc_w}\s+{this}{tail}", " ⟦EXC 0⟧ ")
        s = S(rf"{pre}{this}(?:\s+again)?\s+{exc_w}{tail}", " ⟦EXC 0⟧ ")
        s = S(rf"{pre}without\s+{this}{tail}", " ⟦EXC 0⟧ ")
        s = S(rf"{pre}(?:leaving|keeping|leave)\s+{this}\s+out(?:\s+of\s+(?:the|this)\s+(?:count|total|sum|tally))?{tail}",
              " ⟦EXC 0⟧ ")
        s = S(rf"{pre}{this}\s+(?:is\s+)?left\s+out(?:\s+of\s+(?:the|this)\s+(?:count|total|sum|tally))?{tail}",
              " ⟦EXC 0⟧ ")
        # ", each of 10000 Taka or more," describes the counted payments (a feature filter), not a separate clause
        s = S(r",\s*(each\s+(?:of|for|worth|at)\s+[^,;:]*?)\s*(?=,|\bin the \d+ minutes|$)", r" \1 ")
        s = S(r"(each\s+(?:of|for|worth|at)\s+[^,;:]*?)\s*,\s*(?=in the \d+ minutes)", r"\1 ")
        s = S(rf"{pre}{inc_w}\s+{this}{tail}", " ⟦INC 0⟧ ")
        s = S(rf"{pre}{this}(?:\s+again|\s+also)?\s+{inc_w}{tail}", " ⟦INC 0⟧ ")
        s = S(rf"{pre}(?:the current event|this one|the current one)\s+(?:also\s+)?counts\s+if it qualifies\s*,?",
              " ⟦INC 0⟧ ")
        # empty groups / lists
        s = S(r"\ball of an empty list of conditions(?: (?:are|is) (?:met|true))?(?:,? which is always true)?",
              " ⟦EMPTYALL 0⟧ ")
        s = S(r"\bany (?:one )?of an empty list of conditions(?: (?:are|is) (?:met|true))?(?:,? which is never true)?",
              " ⟦EMPTYANY 0⟧ ")
        s = S(r"\bcontains any of an empty list(?: of values)?(?:,? ignoring case)?(?:,? which is never true)?"
              r"(?:,? ignoring case)?", " ⟦CONTAINS_E 0⟧ ")
        s = S(r"\b(?:is |are |was )?none of an empty list(?: of values)?(?:,? which is always true)?", " ⟦NOTIN_E 0⟧ ")
        s = S(r"\b(?:is |are |was )?one of an empty list(?: of values)?(?:,? which is never true)?", " ⟦IN_E 0⟧ ")
        # age bands before numbers are touched
        s = S(r"\b(?:aged|age)\s+60\s*(?:or (?:more|older|above)|\+)", " aged ⟦AB 60+⟧ ")
        s = S(r"\baged\s+(18\s+to\s+25|26\s+to\s+35|36\s+to\s+45|46\s+to\s+59)\b",
              lambda m: " aged ⟦AB " + re.sub(r"\s+to\s+", "-", m.group(1)) + "⟧ ")
        s = S(r"(?<!⟦AB )\b(18-25|26-35|36-45|46-59|60\+)", lambda m: f" ⟦AB {m.group(1)}⟧ ")
        # lists of event kinds ("transfers, MFS cash-outs, card payments or bill payments", "logged in or made transfers")
        s = re.sub(r"\(\s*(?:\d+|[a-z])\s*\)", " ", s)  # numbered list markers
        s = _KIND_LIST_RE.sub(lambda m: self.tok("K", kinds_in(m.group(0))), s)
        s = s.replace("(", " ").replace(")", " ")
        # value lists
        val = (r"(?:(?:a|an|the)\s+(?:(?:string|number)\s+)?)?(?:⟦(?:Q|K|AB|STR|NUM) \S+⟧|(?-i:[A-Z][A-Z0-9_]*\+?)\b|"
               rf"(?:{_ENUM_PLAIN})\b|(?<![\w.])-?\d+(?![\w.]))")
        vlist = rf"({val}(?:\s*(?:,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+)\s*{val})*)"
        s = S(rf"\bcontains any of (?:these|the following)(?: values| words)?\s*(?:,\s*ignoring case\s*)?:?\s*{vlist}"
              r"(?:\s*,?\s*ignoring case)?", lambda m: self.tok("CONTAINS", self._vals(m.group(1))))
        s = S(rf"(?<!any )(?<!least )\b(?:is |are |was )?(none|one) of(?: these| the following)?(?: values)?\s*:?\s*{vlist}",
              lambda m: self.tok("NOTIN" if m.group(1).lower() == "none" else "IN", self._vals(m.group(2))))
        # commas that only set off a window or come right before the verb are not clause separators
        s = S(r",\s*(?=(?:in|within|during|over) the (?:last |past )?\d+ minutes)", " ")
        s = S(r",\s*(?=(?:is|was|are|were|equals|has been|have been|had been|comes? to|came to|add(?:s|ed)? up)\b)", " ")
        s = S(r",\s*(?=(?:taken|counted|measured|rounded|expressed|computed|calculated|worked out) (?:as|on|in|down)\b)",
              " ")
        # "namely that A, that B" / items that start with "that"
        s = S(r"(?<=[,:;])\s*(?:and\s+|or\s+)?namely\s*(?:,\s*)?", " ")
        s = S(r"(?:(?<=[,:;])|\bnamely)\s*(?:(and|or)\s+)?that\s+(?!hour\b|amount\b|change\b|reset\b|swap\b|one\b)",
              lambda m: f" {m.group(1) or ''} ")
        # comparators
        s = S(r"\b(?:is|was|are|were|be)\s+(?:missing or null|null or missing|absent or null|missing)\b", " ⟦MISSING 0⟧ ")
        s = S(rf"\b(?:no more than|at most|not more than)\s+{NUM}", lambda m: self.tok("LTE", int(m.group(1))))
        s = S(rf"\b(?:at least|no less than|not less than)\s+{NUM}", lambda m: self.tok("GTE", int(m.group(1))))
        s = S(rf"\bmore than\s+{NUM}", lambda m: self.tok("GT", int(m.group(1))))
        s = S(rf"\b(?:less|fewer) than\s+{NUM}", lambda m: self.tok("LT", int(m.group(1))))
        s = S(rf"(?<![\w.]){NUM}({UNIT})\s+or\s+(more|greater|higher|above|less|fewer|lower)\b",
              lambda m: self.tok("GTE" if m.group(3).lower() in ("more", "greater", "higher", "above") else "LTE",
                                 int(m.group(1))) + m.group(2) + " ")
        s = S(r"\b(?:is not equal to|is not equals?|does not equal|doesn't equal|is something other than|is other than|"
              r"is anything other than|is different from)\b", " ⟦NEQ 0⟧ ")
        s = S(r"\b(?:is equal to|equals|is exactly|equal to)\b", " ⟦EQ 0⟧ ")
        s = S(r"\b(?:it is|it's|it\s+is)\s+not the case that\b", " ⟦NOT 0⟧ ")
        # list headers
        nums = r"(?:two|three|four|five|six|seven|eight|\d+)"
        s = S(rf"\b(?:any (?:one )?of|at least one of)(?: (?:these|the following|the))?(?: {nums})?"
              rf"(?: (?:things|conditions))?(?: (?:is|are) (?:true|met)| holds| applies)?\s*:", " ⟦ANYH 0⟧ ")
        s = S(r"\beither of(?: (?:these|the following|the))?(?: two| 2)?(?: (?:things|conditions))?"
              r"(?: (?:is|are) (?:true|met)| holds| applies)?\s*:", " ⟦ANYH 0⟧ ")
        s = S(r"\bboth of(?: (?:these|the following|the))?(?: two| 2)?(?: (?:things|conditions))?"
              r"(?: (?:are|is) (?:true|met)| hold| apply)?\s*:", " ⟦ALLH 0⟧ ")
        s = S(rf"\b(?:all|each) of(?: (?:these|the following|the))?(?: {nums})?(?: (?:things|conditions))?"
              r"(?: (?:are|is) (?:all )?(?:true|met)| hold| apply)?\s*:", " ⟦ALLH 0⟧ ")
        s = S(rf"\ball(?: {nums})?(?: of (?:these|them|the following))?(?: {nums})?(?: (?:things|conditions))?"
              r"(?: (?:are|is) (?:all )?(?:true|met)(?: at once| together)?| hold| apply)\s*:", " ⟦ALLH 0⟧ ")
        s = S(rf"\b(?:these |the following )?{nums} (?:things|conditions)\b[^:.⟦]{{0,40}}[:,](?:\s*namely)?", " ⟦ALLH 0⟧ ")
        s = S(r"\bboth of (?:these|them|the following)\b[^:.⟦]{0,30}[:,]", " ⟦ALLH 0⟧ ")
        return s

    def _vals(self, raw: str) -> list:
        out = []
        for m in re.finditer(rf"⟦(Q|K|AB|STR|NUM) (\S+)⟧|((?-i:[A-Z][A-Z0-9_]*\+?)|(?i:{_ENUM_PLAIN})\b)|"
                             r"(?<![\w.])(-?\d+)(?![\w.])", raw):
            if m.group(4) is not None:  # a number in a list ("is one of these: 22, 23, 0, 1")
                out.append(("N", int(m.group(4))))
            elif m.group(1) in ("Q", "STR"):  # "the string "8000"" in a list: the string, kept exactly
                out.append(("Q", self.store[int(m.group(2))]))
            elif m.group(1) == "NUM":  # "the number 5" in a list
                out.append(("N", self.store[int(m.group(2))]))
            elif m.group(1) == "K":
                out.extend(("W", k) for k in self.store[int(m.group(2))])
            elif m.group(1) == "AB":
                out.append(("W", m.group(2)))
            else:
                out.append(("W", m.group(3)))
        return out


# ----------------------------------------------------------------------------------------------- structure
TOKEN_RE = re.compile(r"⟦[^⟧]*⟧|[\w'+\-]+|[,;:.]")
CONN = {"and", "or"}
STRUCT_HEADS = {"both", "either"}


class Parser:
    def __init__(self, text: str):
        self.lx = Lexer(text)
        self.toks = TOKEN_RE.findall(self.lx.run())
        self.i = 0
        self.last_fact = None

    def peek(self, k=0):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else None

    def at_end(self):
        return self.i >= len(self.toks)

    @staticmethod
    def kind(tok):
        return tok[1:].split(" ", 1)[0] if tok and tok.startswith("⟦") else None

    def skip_punct(self):
        while self.peek() in (",", ";", "."):
            self.i += 1

    def peek_sep(self):
        """The connector after the current item: 'and', 'or', ',' (punctuation only) or None at the end."""
        j = self.i
        punct = False
        while j < len(self.toks) and self.toks[j] in (",", ";", "."):
            punct = True
            j += 1
        if j >= len(self.toks):
            return None, j
        if self.toks[j].lower() in CONN:
            return self.toks[j].lower(), j + 1
        return ("," if punct else None), j

    def parse(self):
        self.skip_punct()
        node = self.parse_seq(None)
        if not self.at_end():
            raise RuleParseError(f"unparsed tail: {' '.join(self.toks[self.i:])}")
        return node

    def parse_seq(self, fixed):
        """Items joined by and / or / commas, up to the end. fixed = 'all' | 'any' from a list header."""
        items = [self.parse_item()]
        conns = set()
        while not self.at_end():
            sep, j = self.peek_sep()
            if sep is None:
                break
            self.i = j
            self.skip_punct()
            if self.at_end():
                break
            if sep in CONN:
                conns.add(sep)
            items.append(self.parse_item())
        if fixed:
            return {fixed: items}
        if len(conns) > 1:
            raise RuleParseError("bare mix of 'and' and 'or'")
        if len(items) == 1:
            return items[0]
        return {"any" if conns == {"or"} else "all": items}

    def parse_item(self):
        tok = self.peek()
        if tok is None:
            raise RuleParseError("expected a condition")
        k = self.kind(tok)
        low = tok.lower()
        if k == "NOT":
            self.i += 1
            return {"not": self.parse_item()}
        if k == "EMPTYALL":
            self.i += 1
            return {"all": []}
        if k == "EMPTYANY":
            self.i += 1
            return {"any": []}
        if k in ("ALLH", "ANYH"):
            self.i += 1
            return self.parse_seq("all" if k == "ALLH" else "any")
        if low == "both":
            self.i += 1
            a = self.parse_item()
            sep, j = self.peek_sep()
            if sep != "and":
                raise RuleParseError("'both' without 'and'")
            self.i = j
            b = self.parse_item()
            return {"all": [a, b]}
        if low == "either":
            self.i += 1
            items = [self.parse_item()]
            while True:
                sep, j = self.peek_sep()
                if sep != "or":
                    break
                self.i = j
                items.append(self.parse_item())
            if len(items) < 2:
                raise RuleParseError("'either' without 'or'")
            return {"any": items}
        return self.parse_clause()

    def parse_clause(self):
        start = self.i
        while not self.at_end():
            t = self.peek()
            if t in (",", ";", ".", ":") or t.lower() in CONN:
                break
            if self.i > start and (t.lower() in STRUCT_HEADS or self.kind(t) in ("NOT", "ALLH", "ANYH")):
                break
            self.i += 1
        toks = self.toks[start:self.i]
        if not toks:
            raise RuleParseError(f"empty clause near {' '.join(self.toks[start:start + 5])}")
        leaf = Clause(toks, self.lx.store, self.last_fact).interpret()
        facts = [l["fact"] for l in (leaf["all"] if "all" in leaf else [leaf])]
        self.last_fact = facts[-1]
        return leaf


# ----------------------------------------------------------------------------------------------- clauses
OPS_CMP = {"GTE": "gte", "LTE": "lte", "GT": "gt", "LT": "lt"}


def L(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


class Clause:
    def __init__(self, toks, store, last_fact):
        self.toks = toks
        self.store = store
        self.last_fact = last_fact

    def val_of(self, t):
        k = Parser.kind(t)
        if k is None:
            return None
        idx = t[1:-1].split(" ", 1)[1]
        if k == "Q":
            return ("Q", self.store[int(idx)])
        if k == "STR":
            return ("S", self.store[int(idx)])
        if k == "NUM":
            return ("N", self.store[int(idx)])
        if k == "AB":
            return ("W", idx)
        return None

    def interpret(self):
        toks = self.toks
        ops = []  # (index, kind, payload)
        for i, t in enumerate(toks):
            k = Parser.kind(t)
            if k in ("GTE", "LTE", "GT", "LT", "NEQ", "EQ", "IN", "NOTIN", "CONTAINS", "MISSING", "IN_E", "NOTIN_E",
                     "CONTAINS_E"):
                idx = int(t[1:-1].split(" ", 1)[1])
                ops.append((i, k, self.store[idx] if idx < len(self.store) else None))
        filt_ops, leaf_ops = [], []
        for o in ops:
            prev = toks[o[0] - 1].lower() if o[0] > 0 else ""
            prev2 = toks[o[0] - 2] if o[0] > 1 else ""
            is_filter = (prev in ("of", "worth", "each", "for", "at") and o[1] in OPS_CMP and len(ops) > 1 and
                         (Parser.kind(prev2) == "K" or bool(_KIND_RE.fullmatch(prev2)) or
                          prev2.lower() in ("payments", "outs", "cash-outs", "cashouts", "transfers", "ones", "each")))
            # "earlier transfers whose date of first paying the payee was missing or null" (a filter, not the leaf)
            if o[1] == "MISSING" and len(ops) > 1 and re.search(r"\bwhose\b", " ".join(toks[:o[0]]), re.I):
                is_filter = True
            (filt_ops if is_filter else leaf_ops).append(o)
        drop = set()
        if len(leaf_ops) == 2 and not filt_ops and all(o[1] in OPS_CMP for o in leaf_ops):
            # the keyword table's own wording: "earlier card payments ... whose amount is at most 100, in the 10
            # minutes ..." -> the comparison between the counted kind and the window is the feature's filter
            low = [t.lower() for t in toks]
            win = next((n for n in range(len(low) - 3) if low[n] in ("in", "during", "over", "within")
                        and low[n + 1] == "the" and low[n + 2].isdigit() and low[n + 3].startswith("minute")), None)
            intro = re.compile(r"(?:whose (?:event\.)?amount (?:is|was)|with an amount of|that (?:were|was)|"
                               r"which (?:were|was)|each(?: of| for| worth)?)$")
            for o in leaf_ops:
                if win is None or o[0] > win:
                    continue
                idx = [n for n in range(max(0, o[0] - 7), o[0]) if low[n] not in (",", ";")]
                m = intro.search(" ".join(low[n] for n in idx))
                if m and any(Parser.kind(t) == "K" or _KIND_RE.fullmatch(t) or
                             t.lower() in ("payments", "transfers", "cash-outs", "cashouts", "outs") for t in toks[:o[0]]):
                    drop.update(idx[len(idx) - len(m.group(0).split()):])
                    leaf_ops.remove(o)
                    filt_ops.append(o)
                    break
        if len(leaf_ops) > 1:
            raise RuleParseError(f"two comparisons in one clause: {' '.join(toks)}")

        op, value, used = None, None, set(drop)
        if leaf_ops:
            i, k, payload = leaf_ops[0]
            used.add(i)
            if k in OPS_CMP:
                op, value = OPS_CMP[k], payload
            elif k in ("IN", "NOTIN", "CONTAINS"):
                op, value = {"IN": "in", "NOTIN": "not_in", "CONTAINS": "contains_any"}[k], payload
            elif k == "MISSING":
                op = "is_missing"
            elif k in ("IN_E", "NOTIN_E", "CONTAINS_E"):
                op, value = {"IN_E": "in", "NOTIN_E": "not_in", "CONTAINS_E": "contains_any"}[k], []
            else:  # EQ / NEQ: the value follows
                op = "eq" if k == "EQ" else "neq"
                v, j = self.value_after(i + 1)
                if v is None:
                    raise RuleParseError(f"no value after {k}: {' '.join(toks)}")
                value = v
                used.update(range(i + 1, j))
        else:
            v, j = self.trailing_value()
            if v is not None:
                op, value = "eq", v
                used.update(j)
        subj_toks = [t for n, t in enumerate(toks) if n not in used]
        subj = " ".join(subj_toks)
        filt = [(k, p) for _, k, p in filt_ops]
        return resolve(subj, op, value, filt, self.store, self.last_fact)

    def value_after(self, j):
        toks = self.toks
        while j < len(toks) and toks[j].lower() in ("to", "the", "a", "an", "value"):
            j += 1
        if j >= len(toks):
            return None, j
        t = toks[j]
        v = self.val_of(t)
        if v is not None:
            return v, j + 1
        if re.fullmatch(r"-?\d+", t):
            return ("N", int(t)), j + 1
        if t.lower() in ("true", "false"):
            return ("B", t.lower() == "true"), j + 1
        if t.lower() == "null":
            return ("NULL", None), j + 1
        if Parser.kind(t) == "K":
            ks = self.store[int(t[1:-1].split(" ", 1)[1])]
            return ("W", ks[0]), j + 1
        # one or two plain words (enum spoken in words)
        words = [t]
        if j + 1 < len(toks) and Parser.kind(toks[j + 1]) is None:
            words.append(toks[j + 1])
        return ("W", " ".join(words)), j + len(words)

    def trailing_value(self):
        """'the hour ... is 3', 'the merchant sells "X"', 'first paid ... 0 days ago', 'the rail is RTGS'."""
        toks = self.toks
        cands = []
        for n, t in enumerate(toks):
            v = self.val_of(t)
            if v is not None and v[0] != "W":
                cands.append((n, v))
            elif re.fullmatch(r"-?\d+", t):
                if n + 1 < len(toks) and toks[n + 1].lower() in ("minutes", "minute") and n > 0 and \
                        toks[n - 1].lower() == "the":
                    continue  # a window "in the 45 minutes before"
                cands.append((n, ("N", int(t))))
            elif t.lower() in ("true", "false") and n > 0 and toks[n - 1].lower() in ("is", "was", "be", "are"):
                cands.append((n, ("B", t.lower() == "true")))
            elif t.lower() == "null" and n > 0 and toks[n - 1].lower() in ("is", "was"):
                cands.append((n, ("NULL", None)))
            elif t in ENUM_WORDS and n > 0 and toks[n - 1].lower() in ("is", "was", "are"):
                cands.append((n, ("W", t)))
            elif Parser.kind(t) == "AB":
                cands.append((n, ("W", t[1:-1].split(" ", 1)[1])))
        if not cands:
            return None, set()
        n, v = cands[-1]
        return v, {n}


# ----------------------------------------------------------------------------------------------- fact resolution
def has(s, *pats):
    return any(re.search(p, s) for p in pats)


def plain(v):
    """Python value of a parsed value token, before fact-specific enum mapping."""
    if v is None:
        return None
    t, x = v
    return x


def enum_value(fact, v):
    """Map a spoken value (word) to the fact's published enum; quoted / typed values are kept exactly."""
    if v is None:
        return None
    t, x = v
    if t != "W":
        return x
    w = str(x).strip()
    lw = w.lower()
    if fact == "event.customer.segment":
        return SEGMENTS.get(lw.rstrip("s") if lw.rstrip("s") in SEGMENTS else lw, w.upper())
    if fact == "event.rail":
        return RAILS.get(lw, w.upper())
    if fact == "event.entry_mode":
        return ENTRY.get(lw, w.upper())
    if fact == "event.verdict":
        return VERDICTS.get(lw, w.upper())
    if fact == "event.type":
        ks = kinds_in(lw)
        return ks[0] if ks else w.upper()
    if fact == "event.customer.age_band":
        return w
    return w


def map_list(fact, vals):
    out = []
    for t, x in vals:
        out.append(enum_value(fact, (t if t != "Q" else "Q", x)))
    return out


FILTERS = {
    "failed": _F._login_failed, "ok": _F._login_ok, "big": _F._amount_at_least_10000,
    "small": _F._amount_at_most_100, "never_paid": _F._payee_never_paid,
}
KEY_ORDER = [_F.ACCOUNT, _F.CUSTOMER, _F.CARD, _F.DEVICE, _F.PAYEE]


def feature_sig(s, filt):
    """Signature of a history feature described by subject s, or None if s does not describe one."""
    win_m = re.search(r"\b(?:in|within|during|over) the (?:last |past )?(\d+) minutes\b", s)
    window = int(win_m.group(1)) if win_m else None
    kinds = []
    for m in re.finditer(r"⟦k (\d+)⟧", s):
        kinds.extend(STORE_REF[0][int(m.group(1))])
    s_nok = re.sub(r"⟦k \d+⟧", " ", s)
    if has(s_nok, r"\boutgoing payments?\b|\bpayments? out\b|\boutgoing\b") and not kinds:
        kinds.extend(OUT4)  # a listed set of kinds ("outgoing payments (transfers and MFS cash-outs)") wins
    if has(s_nok, r"\bfail(?:ed|ure|ing)? (?:to )?log(?:ged)?[- ]?in|\bfailed log[- ]?ins?|\bunsuccessful log|"
                  r"\blog[- ]?ins? (?:that )?failed"):
        kinds.append("LOGIN")
    if has(s_nok, r"\bsim\b"):
        kinds.append("SIM_SWAP")
    if has(s_nok, r"\bmobile financial services?|\bcash (?:was |were )?taken out|\btook (?:out )?cash|"
                  r"\bwithdr[ae]w cash|\bcash withdrawals?"):
        kinds.append("MFS_CASHOUT")
    if has(s_nok, r"\bchanged (?:their |his |her |the )?(?:phone|device)s?\b|\bdevice change|\bmoved (?:the account )?to "
                  r"(?:a )?new device|\bswitched devices?|\bfrom (?:an |the |their )?old device|\bto a new (?:one|device)|"
                  r"\bthat change\b|\bdevice (?:they|the customer|he|she|it) (?:moved|switched|changed) to"):
        kinds.append("DEVICE_CHANGE")
    if has(s_nok, r"\bpassword\b.*\breset|\breset\b.*\bpassword|\bpassword resets?|\b(?:the|that|this|latest|last) "
                  r"reset\b"):
        kinds.append("PASSWORD_RESET")
    if "SIM_SWAP" not in kinds and has(s_nok, r"\b(?:the|that|this|latest|last) swap\b"):
        kinds.append("SIM_SWAP")
    kinds.extend(kinds_in(re.sub(r"\boutgoing payments?\b|\bdevice changes?|\bpassword resets?|\bsim swaps?", " ",
                                 s_nok)))
    if re.search(r"\b(?:the|this|that|same) card\b|\bcard was used\b|\bcard has been used\b", s_nok) and \
            "CARD_TXN" not in kinds:
        kinds.append("CARD_TXN")
    # "it's a transfer to a payee..." / "the event is a transfer" are not history
    types = frozenset(kinds)
    if not types:
        return None
    is_hist_word = has(s, r"\bearlier\b|\bprevious\b|\blatest\b|\blast\b|\bmost recent\b|\bago\b|\bsince\b|"
                          r"\bmoved to\b|\bthat (?:change|reset|swap)\b|"
                          r"\bnumber of\b|\bhow many\b|\btimes\b|\bdifferent\b|\btotal\b|\badd(?:s|ed)? up\b|"
                          r"\blargest\b|\bbiggest\b|\bhighest\b|\bmaximum\b|\bsum\b")
    if window is None and not is_hist_word:
        return None
    if window is None and not has(s, r"\bago\b|\bsince\b|\blatest\b|\blast\b|\bmost recent\b|\bprevious\b|"
                                     r"\bmoved to\b|\bthat (?:change|reset|swap)\b"):
        return None
    # kind of aggregation
    value = None
    dm = re.search(r"\bdifferent (mfs agents?|agents?|accounts?|customers?|people|persons?|devices?|cards?|payees?)",
                   s)
    if dm:
        kind = "distinct"
        noun = dm.group(1)
        value = ("agent_id" if "agent" in noun else "account_id" if "account" in noun else
                 "customer.id" if re.match(r"customer|people|person", noun) else
                 "device_id" if "device" in noun else "card_id" if "card" in noun else "counterparty.account_id")
    elif has(s, r"\blargest\b|\bbiggest\b|\bhighest\b|\bmaximum\b|\bmax\b"):
        kind, value = "max", "amount"
    elif has(s, r"\btotal|\badd(?:s|ed)? up\b|\bsum\b|\baltogether\b|\bcombined\b|\bin all\b|\bworth of\b|"
                r"\bamounting to\b|\bamounts of\b|\bcomes? to\b|\bcame to\b"):
        kind, value = "sum", "amount"
    elif window is None and has(s, r"\b(?:latest|last|most recent|previous)\b|\bmoved to\b|\bthat change\b") and \
            has(s, r"\bmemo\b|\bmethod\b|\bnew device\b|\bmoved to\b|\bdevice (?:id )?(?:it|they|the customer) "
                   r"(?:moved|changed|switched) to|\bdevice after\b"):
        kind = "last"
        value = "memo" if "memo" in s else "method" if "method" in s else "new_device_id"
    elif window is None:
        kind = "mins_since"
    else:
        kind = "count"
    # key
    s_key = re.sub(r"\bdifferent \w+(?: \w+)?", " ", s)
    s_key = re.sub(r"\bcard payments?\b|\bdevice changes?\b|\bchanged (?:their |the )?devices?\b|\bnew device\b|"
                   r"\bmoved to\b", " ", s_key)
    if kind == "last" and value == "new_device_id":
        s_key = re.sub(r"\bdevices?\b", " ", s_key)
    if has(s, r"\bnever (?:been )?paid|\bnew payees|\bnot paid before"):  # describes the filter, not the key
        s_key = re.sub(r"\b(?:to )?(?:new )?(?:payees|recipients)\b", " ", s_key)
    key = None
    if has(s_key, r"\bpayee|\bcounterparty|\bbeneficiar|\breceiving account|\brecipient"):
        key = _F.PAYEE
    elif has(s_key, r"\bcard\b"):
        key = _F.CARD
    elif has(s_key, r"\bdevice\b|\bphone\b"):
        key = _F.DEVICE
    elif has(s_key, r"\bcustomer\b|\bthey\b|\btheir\b|\bperson\b|\bhe\b|\bshe\b"):
        key = _F.CUSTOMER
    elif has(s_key, r"\baccount\b|\bits\b"):
        key = _F.ACCOUNT
    f = None
    if has(s, r"\bfail"):
        f = "failed"
    elif has(s, r"\bsuccess|\bsucceeded|\bworked\b"):
        f = "ok"
    untabled = False
    for k, v in filt:
        if k == "MISSING":
            f = "never_paid"
        elif k == "GTE" and v == 10000:
            f = "big"
        elif k == "LTE" and v == 100:
            f = "small"
        else:  # a threshold the keyword table does not define: this leaf is undefined, the rule lives (§1.6 item 5)
            untabled = True
    if kind in ("sum", "count", "max") and has(s, r"\bnever (?:been )?paid|\bnew payees?|\bnot paid before|"
                                                 r"\bfirst time"):
        f = "never_paid"
    if f == "never_paid" and key == _F.PAYEE:  # "payee" described the filter ("first paying the payee"), not the key
        key = _F.CUSTOMER if has(s_key, r"\bcustomer\b|\bthey\b|\btheir\b") and not has(s_key, r"\baccount\b") \
            else _F.ACCOUNT
    if untabled:
        f = "untabled"  # matches no feature (match_feature), whatever else the clause says
    inc = True if "⟦inc" in s else False if "⟦exc" in s else None
    return {"kind": kind, "types": types, "window": window, "key": key, "filter": f, "inc": inc, "value": value}


def match_feature(sig):
    if sig["filter"] == "untabled":
        return None
    cands = []
    for f in FEATURES.values():
        if f.kind != sig["kind"] or frozenset(f.types) != sig["types"]:
            continue
        if (f.window if f.kind not in ("last", "mins_since") else None) != sig["window"]:
            continue
        want = FILTERS.get(sig["filter"]) if sig["filter"] else None
        if f.filt is not want:
            continue
        if sig["value"] and f.value and sig["kind"] in ("distinct", "last") and f.value != sig["value"]:
            continue
        cands.append(f)
    if sig["key"] is not None and sig["kind"] not in ("mins_since", "last"):  # those are unique without a key
        keyed = [f for f in cands if f.key == sig["key"]]
        cands = keyed
    if sig["inc"] is not None:
        cands = [f for f in cands if f.include_current == sig["inc"]]
    elif len(cands) > 1:
        excl = [f for f in cands if not f.include_current]
        cands = excl or cands
    if len(cands) > 1:
        cands.sort(key=lambda f: KEY_ORDER.index(f.key))
    return cands[0].name if cands else None


STORE_REF = [None]  # the lexer store of the clause being resolved (for kinds tokens)


def resolve(subj, op, value, filt, store, last_fact):
    STORE_REF[0] = store
    s = " " + subj.lower() + " "
    s = re.sub(r"\s+", " ", s)

    def out(fact, default_op=None, default_val=None, force=False):
        o, v = op, value
        if o is None or force:
            if default_op is None:
                raise RuleParseError(f"no comparison for '{subj}'")
            o, v = default_op, ("RAW", default_val)
        if o in ("in", "not_in", "contains_any"):
            vv = v if isinstance(v, list) else []
            return L(fact, o, map_list(fact, vv) if o != "contains_any" else [x for _, x in vv])
        if o == "is_missing":
            return L(fact, o)
        if isinstance(v, tuple) and v[0] == "RAW":
            return L(fact, o, v[1])
        if o in ("gt", "gte", "lt", "lte"):
            return L(fact, o, v)
        return L(fact, o, enum_value(fact, v) if isinstance(v, tuple) else v)

    # "that hour", "that amount": the previous clause's fact. "this amount" / "the same amount" are NOT anaphora:
    # they are the current event's amount (event.amount, resolved below), whatever the previous clause talked about.
    if re.fullmatch(r" (?:that (?:hour|amount|number|count|value|total|fact|one)|"
                    r"(?:this|the same) (?:hour|number|count|value|total|fact|one)) (?:is|was)? ?", s) \
            and last_fact:
        return out(last_fact)

    # ---- things the keyword table never defines (scores, ratings): a missing fact (§1.6 item 5)
    if has(s, r"\bscores?\b|\bratings?\b|\brisk\b|\btrust\b|\breputation\b|\bprobability\b|\blikelihood\b|"
              r"\bconfidence\b|\bvelocity\b"):
        if op is None:
            raise RuleParseError(f"undefined fact without a comparison: {subj}")
        return out("undefined:" + subj.strip()[:80])

    # ---- built-ins that look like history but are not
    if has(s, r"beneficiar") and has(s, r"\bago\b|\bminutes?\b|\bsince\b") and not has(s, r"\bin the \d+ minutes"):
        return out("counterparty.mins_since_beneficiary_add")
    if has(s, r"\bfirst paid\b|\bfirst (?:sent|transferred)\b|\bfirst payment to\b") and has(s, r"\bdays?\b"):
        return out("counterparty.first_seen_days")

    # ---- history features
    sig = feature_sig(s, filt)
    if sig is not None and sig["kind"] == "mins_since" and (
            op in ("in", "not_in", "contains_any") or
            (isinstance(value, tuple) and value[0] in ("Q", "S", "W"))):
        # a text value about the latest reset / device change / memo: the "last ..." feature, not minutes since
        last_val = {"PASSWORD_RESET": "method", "DEVICE_CHANGE": "new_device_id"}.get(next(iter(sig["types"])), "memo")
        sig = {**sig, "kind": "last", "value": last_val, "key": None, "filter": None}
    if sig is not None:
        name = match_feature(sig)
        if name is None:
            if op is None:
                raise RuleParseError(f"history clause without a comparison: {subj}")
            return out("undefined:" + subj.strip()[:80])
        return out(name)
    if filt:
        raise RuleParseError(f"unexpected inner comparison in '{subj}'")

    # ---- built-in facts
    if has(s, r"percent|%") and has(s, r"average|monthly"):
        return out("txn.amount_pct_of_monthly_avg")
    if has(s, r"average monthly|monthly average|avg monthly"):
        return out("event.customer.avg_monthly_out")
    if has(s, r"\bbalance\b|could still spend|can still spend|available"):
        return out("account.balance")
    if has(s, r"\bhour\b|o'clock"):
        return out("txn.hour")
    if has(s, r"\b(?:home|usual) (?:city|district|place|area|location|geo)|\bhome geo|\bat home\b|"
              r"\bcustomer's home\b|\btheir home\b"):
        # a quoted value, or a list of them ("is none of these: "Dhaka", "Khulna""): the home city itself
        if op is not None and ((isinstance(value, tuple) and value[0] in ("Q", "S")) or isinstance(value, list)) and \
                not has(s, r"\bwhether\b|\bmade (?:in|from|at)\b|\bdone (?:in|from|at)\b|\bhappened (?:in|at)\b"):
            return out("event.customer.home_geo")
        neg = has(s, r"\bother than\b|\boutside\b|\bnot in\b|\baway from\b|\bnot (?:made |done )?(?:in|from|at)\b|"
                     r"\bdifferent from\b|\belsewhere\b")
        if op is not None:
            return out("txn.geo_is_home")
        return out("txn.geo_is_home", "eq", not neg)
    new_flag = None
    if has(s, r"never (?:been )?paid|not paid (?:\w+ )?before|new payee|payee is new|payee (?:that |who )?"
              r"(?:is|was) new|paid before|first time"):
        neg = not has(s, r"never|not paid|new payee|is new|was new|first time")
        if op is not None:
            return out("counterparty.is_new")
        new_flag = L("counterparty.is_new", "eq", not neg)
        s = re.sub(r"\bto (?:a |the )?(?:payee|recipient|account)\b.*$", " ", s)  # the rest describes the payee
    if has(s, r"confirmed|fraudster|known fraud"):
        return out("counterparty.confirmed_fraud", "eq", True)
    if has(s, r"last active|inactive|last activity|days since .*active|dormant for"):
        return out("event.customer.last_active_days")
    if has(s, r"account (?:was )?opened|account age|age of the account|account (?:is|was) .*?days old|opened .* days"):
        return out("event.customer.account_age_days")
    if has(s, r"age band|\baged\b|\bage\b"):
        return out("event.customer.age_band")

    flags = []  # facts said in plain words, no comparison ("the customer is elderly", "sent by RTGS")
    seg_m = re.search(r"\b(expat family|elderly|students?|salaried|business|general)\b(?: customers?| segment)?", s)
    if has(s, r"\bsegment\b") and not (seg_m and op is None):
        return out("event.customer.segment")
    if seg_m and op is None:
        flags.append(L("event.customer.segment", "eq", SEGMENTS[seg_m.group(1).rstrip("s") if
                                                                  seg_m.group(1) != "business" else "business"]))
    rail_m = re.search(r"\b(npsb|beftn|rtgs|internal)\b", s)
    if has(s, r"\brail\b") and not (rail_m and op is None):
        return out("event.rail")
    if rail_m and op is None:
        flags.append(L("event.rail", "eq", RAILS[rail_m.group(1)]))
    if has(s, r"\bentry mode\b|how the card was used"):
        return out("event.entry_mode")
    em = re.search(r"\b(online|point of sale|point-of-sale|pos)\b", s)
    if em and op is None:
        flags.append(L("event.entry_mode", "eq", ENTRY[em.group(1)]))
    if new_flag is not None:
        flags.insert(0, new_flag)
    if flags:
        return flags[0] if len(flags) == 1 else {"all": flags}

    # "the event is a device change", "it's an MFS cash-out", "the event is one of these: ..."
    ks = kinds_in(s) + [k for m in re.finditer(r"⟦k (\d+)⟧", s) for k in store[int(m.group(1))]]
    if re.search(r"\b(?:the event|this event|it|this)\s+(?:is|was|'s)\s+(?:a|an)\b|^ ?it's (?:a|an)\b", s) and ks \
            and op is None:
        return L("event.type", "eq", ks[0])
    if re.fullmatch(r" ?(?:it|this|the event|this event|the event's type|the event type|the type of (?:the |this )?event|"
                    r"the kind of event)(?: is| was)? ?", s) and op in ("in", "not_in", "eq", "neq"):
        return out("event.type")
    if has(s, r"\bseq\b|ref(?:erence)? ?seq|earlier event the verdict|event (?:that |the )?verdict "
              r"(?:concerns|is about|refers to)"):
        return out("event.ref_seq")

    if has(s, r"merchant"):
        if has(s, r"country"):
            return out("event.merchant.country")
        if has(s, r"categor|sells|kind of|type of|what the merchant"):
            return out("event.merchant.category")
        return out("event.merchant.id")
    if has(s, r"biller|kind of bill|type of bill|bill category|bill is for|bill (?:was )?for"):
        return out("event.biller_category")
    if has(s, r"beneficiar|saved payee|added payee|saved as an? payee|added as an? payee"):
        if has(s, r"\bbank\b"):
            return out("event.beneficiary.bank")
        if has(s, r"\bname\b"):
            return out("event.beneficiary.name")
        return out("event.beneficiary.account_id")
    if has(s, r"payee|counterparty|recipient|receiving"):
        if has(s, r"\bbank\b"):
            return out("event.counterparty.bank")
        if has(s, r"\bname\b|\bcalled\b"):
            return out("event.counterparty.name")
        if has(s, r"first seen|first paid on|date"):
            return out("event.counterparty.first_seen")
        return out("event.counterparty.account_id")
    if has(s, r"\bmemo\b|\bnote\b|\breference\b|\bwrote\b"):
        return out("event.memo")
    if has(s, r"\bagent\b"):
        return out("event.agent_id")
    if has(s, r"source country|country (?:the|this) remittance|remittance came from|came from|sent from abroad"):
        return out("event.source_country")
    if has(s, r"salary|\bsource\b|who paid"):
        return out("event.source")
    if has(s, r"verdict"):
        return out("event.verdict")
    if has(s, r"ref(?:erence)? ?seq|earlier event the verdict"):
        return out("event.ref_seq")
    if has(s, r"succe|log[- ]?in (?:worked|failed)|login failed|login worked"):
        if op is not None:
            return out("event.success")
        return out("event.success", "eq", not has(s, r"fail|unsuccess"))
    if has(s, r"old device|device before|previous device"):
        return out("event.old_device_id")
    if has(s, r"new device|device after"):
        return out("event.new_device_id")
    if has(s, r"\bmethod\b|reset by|reset through|reset via|\bhow (?:the |their |the customer's )?password was reset"):
        return out("event.method")
    if has(s, r"\bdevice\b|\bphone\b"):
        return out("event.device_id")
    if has(s, r"\bcard\b"):
        return out("event.card_id")
    if has(s, r"\bgeo\b|\bcity\b|\bdistrict\b|\bwhere\b|\bplace\b|\blocation\b|\bmade in\b|\bmade from\b|"
              r"\bdone in\b|\bfrom\b"):
        return out("event.geo")
    if has(s, r"\bamount\b|\btaka\b|\bsum\b"):
        return out("event.amount")
    if has(s, r"event type|type of (?:the )?event|\bkind of event"):
        return out("event.type")
    if has(s, r"customer(?:'s)? (?:id|identifier)|\bthe customer is\b") and op is not None:
        return out("event.customer.id")
    if has(s, r"account(?:'s)? (?:id|identifier)|\bthe account is\b|account number|\bown account\b|"
              r"\baccount at the bank\b") and op is not None:  # keyword table: "The customer's own account at the bank"
        return out("event.account_id")
    ks = kinds_in(s) + [k for m in re.finditer(r"⟦k (\d+)⟧", s) for k in store[int(m.group(1))]]
    if ks and has(s, r"\b(?:it|this|the event|this event)\b|\bis an?\b|\bit's\b"):
        if op is None:
            return L("event.type", "eq", ks[0])
        return out("event.type")
    if has(s, r"\bevent\b|\bit\b|\bthis\b") and op in ("in", "not_in"):
        return out("event.type")
    if op is None:  # no comparison and no known phrase: refuse rather than guess (a guess under "not" fires always)
        raise RuleParseError(f"unrecognised clause: {subj}")
    return out("undefined:" + subj.strip()[:80])


def compile_condition(text_without_outcome: str) -> dict:
    return Parser(text_without_outcome).parse()


# ----------------------------------------------------------------------------------------------- outcome removal
_REASON = (r"(?:as (?:an? )?(?:account takeover|mule activity|social engineering scam|card testing|"
           r"dormant reactivation)|with no fraud reason|for no fraud reason)")
_OUTCOME_RES = [
    re.compile(r"(?:,\s*|\s+)?(?:and\s+)?(?:then\s+)?(?:(?:we|you)\s+(?:should\s+)?)?(?:decline|hold|approve)\s+it"
               r"(?:\s+for\s+(?:the\s+)?analysts?)?(?:\s*,?\s*" + _REASON + r")?", re.I),
    re.compile(r"(?:,\s*|\s+)?(?:and\s+)?(?:also\s+)?freeze the (?:customer's )?account", re.I),
    re.compile(r"(?:[,.]\s*|\s+)?(?:and\s+)?(?:once (?:that|it|this|the rule) (?:matches|applies),?\s*)?(?:then\s+)?"
               r"(?:don't|do not|dont)\s+check any (?:further|more|other) rules?", re.I),
    re.compile(r"(?:[,.]\s*|\s+)?(?:and\s+)?(?:then\s+)?keep checking the rest(?: of the rules)?(?: afterwards)?", re.I),
    re.compile(r"(?:,\s*|\s+)?" + _REASON, re.I),
]


_FILLER_WORD = (r"(?:okay|ok|alright|all right|right|so|now|well|here's|here is|here|a|an|the|next|one|this|that|"
                r"one's|this one's|that one's|it's|that's|is|it|for|said|applies|apply|long|short|simple|easy|quick|"
                r"but|another|rule|bear|stay|with|me|night|i|know|and|then|again|last|final|good|fine|thanks|listen|"
                r"note|please|remember|stuff|ready|here's|goes|at|once)")
_FILLER_RE = re.compile(rf"(?:{_FILLER_WORD}[\s,:;.!?—-]*)*", re.I)


def _strip_filler(seg: str) -> str:
    # whole sentences made only of filler words are dropped
    parts = re.split(r"(?<=[.!?:])\s+", seg)
    parts = [p for p in parts if not _FILLER_RE.fullmatch(p.strip())]
    seg = " ".join(parts).strip()
    # a filler lead-in before "if" / "when"
    m = re.match(r"^(.*?)\b(?:if|when|whenever)\b", seg, re.I | re.S)
    if m and m.group(1) and _FILLER_RE.fullmatch(m.group(1).strip()):
        seg = seg[len(m.group(1)):]
    return re.sub(r"^[\s.,;:]+|[\s.,;:]+$", "", seg)


def strip_outcome(text: str) -> str:
    q = []
    t = re.sub(r'"[^"]*"|“[^”]*”', lambda m: (q.append(m.group(0)), f"\x00{len(q) - 1}\x00")[1], text)
    t = t.replace("’", "'")
    for r in _OUTCOME_RES:
        t = r.sub(" ¶ ", t)
    t = re.sub(r"\bonce (?:that|it|this) (?:matches|applies),?", " ¶ ", t, flags=re.I)
    segs = [x for x in (re.sub(r"^[\s.,;:]+|[\s.,;:]+$", "", seg) for seg in t.split("¶")) if x]
    # spoken filler around the rule ("Okay, next one, bear with me.", "Here's one:", "It applies when ...")
    segs = [_strip_filler(x) for x in segs]
    segs = [x for x in segs if x]
    if len(segs) != 1:
        raise RuleParseError(f"could not isolate the condition ({len(segs)} parts)")
    c = segs[0]
    c = re.sub(r"^(?:(?:and|then|but|only|so|that is|that's|this is|this applies|it applies)\s+)*"
               r"(?:if|when|whenever|where)\b\s*,?\s*", "", c, flags=re.I)
    c = re.sub(r"^(?:that is when|that's when)\s+", "", c, flags=re.I)
    c = re.sub(r",?\s*then$", "", c, flags=re.I)
    return re.sub(r"\x00(\d+)\x00", lambda m: q[int(m.group(1))], c)


def compile_when(text: str) -> dict:
    return compile_condition(strip_outcome(text))
