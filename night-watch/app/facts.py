"""Resolve a fact keyword (event.*, built-in, or f.*) for the current event (Rule Language §1.5)."""
from __future__ import annotations

from .features import FEATURES, Rec, compute
from .util import MISSING, get_path, is_int, parse_date, ts_date, ts_hour

MONEY_OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
MONEY_IN = ("SALARY_CREDIT", "REMITTANCE_IN")

# Event-field keywords of the table. Anything else under event.* counts as missing.
EVENT_KEYWORDS = frozenset(
    "event." + p
    for p in """type amount account_id customer.id customer.segment customer.age_band
    customer.account_age_days customer.last_active_days customer.avg_monthly_out customer.home_geo
    geo device_id rail memo counterparty.account_id counterparty.bank counterparty.name
    counterparty.first_seen agent_id card_id merchant.id merchant.category merchant.country
    entry_mode biller_category source source_country success old_device_id new_device_id method
    beneficiary.account_id beneficiary.bank beneficiary.name ref_seq verdict""".split()
)

BUILTINS = frozenset(
    {
        "account.balance",
        "txn.hour",
        "txn.geo_is_home",
        "txn.amount_pct_of_monthly_avg",
        "counterparty.is_new",
        "counterparty.first_seen_days",
        "counterparty.confirmed_fraud",
        "counterparty.mins_since_beneficiary_add",
    }
)

ALL_KEYWORDS = EVENT_KEYWORDS | BUILTINS | frozenset(FEATURES)


def is_reported(name: str) -> bool:
    """Facts echoed in a response: built-ins and features the table defines (never event.*)."""
    return name in BUILTINS or name in FEATURES


class FactContext:
    """Everything needed to compute facts for one event, with memoisation."""

    def __init__(self, ev: dict, t: int, history: list[Rec], available_before: int | None,
                 fraud_payees: set):
        self.ev = ev
        self.t = t
        self.history = history
        self.available_before = available_before
        self.fraud_payees = fraud_payees
        self._memo: dict[str, object] = {}

    def get(self, name: str):
        if name not in self._memo:
            self._memo[name] = self._resolve(name)
        return self._memo[name]

    def _resolve(self, name: str):
        ev = self.ev
        typ = ev.get("type")
        if name in EVENT_KEYWORDS:
            return get_path(ev, name[len("event."):])
        if name in FEATURES:
            return compute(FEATURES[name], ev, self.t, self.history)
        if name not in BUILTINS:
            return MISSING  # not in the keyword table

        money_out = typ in MONEY_OUT
        is_transfer = typ == "TRANSFER"
        if name == "account.balance":
            return self.available_before if money_out and self.available_before is not None else MISSING
        if name == "txn.hour":
            return ts_hour(ev["ts"]) if money_out else MISSING
        if name == "txn.geo_is_home":
            geo = get_path(ev, "geo")
            home = get_path(ev, "customer.home_geo")
            if not money_out or geo is MISSING or home is MISSING:
                return MISSING
            return geo == home
        if name == "txn.amount_pct_of_monthly_avg":
            amt = get_path(ev, "amount")
            avg = get_path(ev, "customer.avg_monthly_out")
            if not money_out or not is_int(amt) or not is_int(avg):
                return MISSING
            return (amt * 100) // max(1, avg)
        if not is_transfer:
            return MISSING
        if name == "counterparty.is_new":
            return get_path(ev, "counterparty.first_seen") is MISSING
        if name == "counterparty.first_seen_days":
            d = parse_date(get_path(ev, "counterparty.first_seen"))
            return MISSING if d is None else (ts_date(ev["ts"]) - d).days
        if name == "counterparty.confirmed_fraud":
            payee = get_path(ev, "counterparty.account_id")
            return MISSING if payee is MISSING else payee in self.fraud_payees
        if name == "counterparty.mins_since_beneficiary_add":
            payee = get_path(ev, "counterparty.account_id")
            cust = get_path(ev, "customer.id")
            if payee is MISSING or cust is MISSING:
                return MISSING
            for rec in reversed(self.history):
                if (rec.type == "BENEFICIARY_ADD"
                        and get_path(rec.ev, "customer.id") == cust
                        and get_path(rec.ev, "beneficiary.account_id") == payee):
                    return (self.t - rec.t) // 60
            return MISSING
        return MISSING
