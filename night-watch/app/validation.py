"""Request validation (Problem Statement §7, §8.4). Returns an error code or None.

Each invalid test event has exactly one problem, so the order of checks matters little.
🟡 HUMAN REVIEW: what counts as an "impossible value" is partly our judgement (marked JUDGEMENT below).
"""
from __future__ import annotations

from .util import is_int, parse_date, parse_ts

SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}
RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY_MODES = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}

EVENT_TYPES = {
    "ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE", "LOGIN",
    "MFS_CASHOUT", "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT",
    "SESSION_END", "SESSION_START", "SIM_SWAP", "TRANSFER",
}
MONEY_TYPES = {"BILL_PAY", "CARD_TXN", "MFS_CASHOUT", "TRANSFER", "SALARY_CREDIT", "REMITTANCE_IN"}

MISSING_FIELD = "MISSING_FIELD"
INVALID_FIELD = "INVALID_FIELD"


class Invalid(Exception):
    def __init__(self, code: str):
        self.code = code


# --- field checkers -----------------------------------------------------------------------

def _req(obj: dict, key: str):
    if not isinstance(obj, dict) or key not in obj or obj[key] is None:
        raise Invalid(MISSING_FIELD)
    return obj[key]


def _str(obj, key, nonempty=False):
    v = _req(obj, key)
    if not isinstance(v, str) or (nonempty and v == ""):
        raise Invalid(INVALID_FIELD)
    return v


def _int(obj, key, minimum=None):
    v = _req(obj, key)
    if not is_int(v) or (minimum is not None and v < minimum):
        raise Invalid(INVALID_FIELD)
    return v


def _bool(obj, key):
    v = _req(obj, key)
    if not isinstance(v, bool):
        raise Invalid(INVALID_FIELD)
    return v


def _enum(obj, key, allowed):
    v = _req(obj, key)
    if not isinstance(v, str) or v not in allowed:
        raise Invalid(INVALID_FIELD)
    return v


def _ts(obj, key):
    v = _req(obj, key)
    t = parse_ts(v)
    if t is None:
        raise Invalid(INVALID_FIELD)
    return t


def _obj(obj, key):
    v = _req(obj, key)
    if not isinstance(v, dict):
        raise Invalid(INVALID_FIELD)
    return v


def _customer(ev):
    c = _obj(ev, "customer")
    _str(c, "id")
    _enum(c, "segment", SEGMENTS)
    _enum(c, "age_band", AGE_BANDS)
    _int(c, "account_age_days", 0)  # JUDGEMENT: negative days are impossible
    _int(c, "last_active_days", 0)  # JUDGEMENT
    _int(c, "avg_monthly_out", 0)  # "Can be 0"
    _str(c, "home_geo")


def _amount(ev):
    v = _req(ev, "amount")
    if not is_int(v) or v <= 0:
        raise Invalid(INVALID_FIELD)


def _memo(ev):
    if "memo" in ev and ev["memo"] is not None and not isinstance(ev["memo"], str):
        raise Invalid(INVALID_FIELD)


def _counterparty(ev):
    cp = _obj(ev, "counterparty")
    _str(cp, "account_id")
    _str(cp, "bank")
    _str(cp, "name")
    if "first_seen" not in cp:  # the key itself is required, null is allowed
        raise Invalid(MISSING_FIELD)
    if cp["first_seen"] is not None and parse_date(cp["first_seen"]) is None:
        raise Invalid(INVALID_FIELD)


def _merchant(ev):
    m = _obj(ev, "merchant")
    _str(m, "id")
    _str(m, "category")
    _str(m, "country")


def _beneficiary(ev):
    b = _obj(ev, "beneficiary")
    _str(b, "account_id")
    _str(b, "bank")
    _str(b, "name")


def _config(ev):
    cfg = _obj(ev, "config")
    _ts(cfg, "night_start")
    _ts(cfg, "night_end")
    _int(cfg, "hold_capacity_per_hour", 0)
    _int(cfg, "gap_timeout_ms", 0)
    accounts = _req(cfg, "accounts")
    if not isinstance(accounts, list):
        raise Invalid(INVALID_FIELD)
    for a in accounts:
        if not isinstance(a, dict):
            raise Invalid(INVALID_FIELD)
        _str(a, "account_id")
        _str(a, "customer_id")
        _int(a, "balance", 0)
    _ruleset(cfg)


def _ruleset(holder):
    # Rulesets from the grader are always well-formed (Rule Language §1.1); check only the shape we rely on.
    rs = _obj(holder, "rules")
    rules = _req(rs, "rules")
    if not isinstance(rules, list):
        raise Invalid(INVALID_FIELD)


TYPE_CHECKS = {
    "ANALYST_VERDICT": lambda e: (_int(e, "ref_seq", 1), _enum(e, "verdict", VERDICTS)),
    "BENEFICIARY_ADD": lambda e: (_customer(e), _beneficiary(e)),
    "BILL_PAY": lambda e: (_customer(e), _str(e, "account_id"), _amount(e), _str(e, "biller_category")),
    "CARD_TXN": lambda e: (_customer(e), _str(e, "account_id"), _amount(e), _str(e, "card_id"),
                           _merchant(e), _enum(e, "entry_mode", ENTRY_MODES)),
    "DEVICE_CHANGE": lambda e: (_customer(e), _str(e, "old_device_id"), _str(e, "new_device_id")),
    "LOGIN": lambda e: (_customer(e), _str(e, "device_id"), _str(e, "geo"), _bool(e, "success")),
    "MFS_CASHOUT": lambda e: (_customer(e), _str(e, "account_id"), _amount(e), _str(e, "agent_id"),
                              _str(e, "geo"), _memo(e)),
    "PASSWORD_RESET": lambda e: (_customer(e), _str(e, "device_id"), _str(e, "method")),
    "REMITTANCE_IN": lambda e: (_customer(e), _str(e, "account_id"), _amount(e), _str(e, "source_country")),
    "RULES_UPDATE": lambda e: _ruleset(e),
    "SALARY_CREDIT": lambda e: (_customer(e), _str(e, "account_id"), _amount(e), _str(e, "source")),
    "SESSION_END": lambda e: None,
    "SESSION_START": lambda e: _config(e),
    "SIM_SWAP": lambda e: _customer(e),
    "TRANSFER": lambda e: (_customer(e), _str(e, "account_id"), _amount(e), _enum(e, "rail", RAILS),
                           _str(e, "device_id"), _str(e, "geo"), _counterparty(e), _memo(e)),
}


def validate_event(ev: dict) -> str | None:
    """Session-independent checks. Returns an error code or None."""
    try:
        _str(ev, "session_id", nonempty=True)
        _int(ev, "seq", 1)
        typ = _req(ev, "type")
        if not isinstance(typ, str):
            raise Invalid(INVALID_FIELD)
        t = _ts(ev, "ts")
        r = _ts(ev, "received_at")
        if r < t:  # JUDGEMENT: "received_at is never earlier than ts"
            raise Invalid(INVALID_FIELD)
        if typ not in EVENT_TYPES:
            return "UNKNOWN_TYPE"
        TYPE_CHECKS[typ](ev)
    except Invalid as e:
        return e.code
    return None


def validate_accounts(ev: dict, accounts: dict) -> str | None:
    """UNKNOWN_ACCOUNT: a money event's account_id, or an INTERNAL transfer's payee, is not tonight's."""
    if ev["type"] in MONEY_TYPES and ev["account_id"] not in accounts:
        return "UNKNOWN_ACCOUNT"
    if ev["type"] == "TRANSFER" and ev["rail"] == "INTERNAL" and ev["counterparty"]["account_id"] not in accounts:
        return "UNKNOWN_ACCOUNT"
    return None
