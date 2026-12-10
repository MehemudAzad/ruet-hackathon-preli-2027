"""Every feature (f.*) of the keyword table, implemented exactly as the table defines it.

Rule Language §1.6:
  * history = every valid, non-duplicate event already processed tonight, in seq order;
  * a past event counts only if it has the same value as the current event at the key;
    if the current event has no value at the key the feature is missing;
  * window "in the W minutes before" = ts in [t - W, t], both ends included;
  * minutes "since" are whole minutes, rounded down.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .util import MISSING, get_path, is_int, jkey

OUT4 = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")

ACCOUNT = "account_id"
CUSTOMER = "customer.id"
CARD = "card_id"
DEVICE = "device_id"
PAYEE = "counterparty.account_id"


@dataclass(frozen=True)
class Feat:
    name: str
    kind: str  # count | sum | distinct | max | last | mins_since
    types: tuple
    key: str
    window: Optional[int] = None  # minutes; None for last / mins_since
    include_current: bool = False
    value: Optional[str] = None  # path read by sum / max / distinct / last
    filt: Optional[Callable[[dict], bool]] = None


def _login_failed(ev):
    return get_path(ev, "success") is False


def _login_ok(ev):
    return get_path(ev, "success") is True


def _amount_at_least_10000(ev):
    a = get_path(ev, "amount")
    return is_int(a) and a >= 10000


def _amount_at_most_100(ev):
    a = get_path(ev, "amount")
    return is_int(a) and a <= 100


def _payee_never_paid(ev):
    return get_path(ev, "counterparty.first_seen") is MISSING


_FEATS: list[Feat] = [
    Feat("f.agents_90m", "distinct", ("MFS_CASHOUT",), ACCOUNT, 90, True, "agent_id"),
    Feat("f.bills_20m", "count", ("BILL_PAY",), ACCOUNT, 20),
    Feat("f.card_30m", "count", ("CARD_TXN",), CARD, 30),
    Feat("f.card_cnt_5m", "count", ("CARD_TXN",), CARD, 5),
    Feat("f.card_count_10m", "count", ("CARD_TXN",), CARD, 10),
    Feat("f.card_max_120m", "max", ("CARD_TXN",), CARD, 120, True, "amount"),
    Feat("f.card_max_30m", "max", ("CARD_TXN",), CARD, 30, False, "amount"),
    Feat("f.card_txn_15m", "count", ("CARD_TXN",), CARD, 15),
    Feat("f.cash_count_60m", "count", ("MFS_CASHOUT",), CUSTOMER, 60),
    Feat("f.cash_max_45m", "max", ("MFS_CASHOUT",), ACCOUNT, 45, False, "amount"),
    Feat("f.cashouts_10m", "count", ("MFS_CASHOUT",), ACCOUNT, 10),
    Feat("f.cp_senders_30m", "distinct", ("TRANSFER",), PAYEE, 30, True, "account_id"),
    Feat("f.cust_amt_60m", "sum", ("TRANSFER", "LOGIN"), CUSTOMER, 60, False, "amount"),
    Feat("f.dev_big_60m", "count", ("TRANSFER", "MFS_CASHOUT"), DEVICE, 60, filt=_amount_at_least_10000),
    Feat("f.dev_fail_30m", "count", ("LOGIN",), DEVICE, 30, filt=_login_failed),
    Feat("f.dev_people_60m", "distinct", ("LOGIN", "TRANSFER"), DEVICE, 60, False, "customer.id"),
    Feat("f.devices_60m", "distinct", ("LOGIN",), CUSTOMER, 60, False, "device_id"),
    Feat("f.failed_25m", "count", ("LOGIN",), CUSTOMER, 25, filt=_login_failed),
    *[Feat(f"f.failed_logins_{n}m", "count", ("LOGIN",), CUSTOMER, n, filt=_login_failed) for n in (20, 30, 45, 60)],
    Feat("f.last_memo", "last", ("TRANSFER",), ACCOUNT, value="memo"),
    Feat("f.last_out_memo", "last", ("TRANSFER", "MFS_CASHOUT"), ACCOUNT, value="memo"),
    Feat("f.last_reset_method", "last", ("PASSWORD_RESET",), CUSTOMER, value="method"),
    Feat("f.mins_since_device_change", "mins_since", ("DEVICE_CHANGE",), CUSTOMER),
    Feat("f.mins_since_fail", "mins_since", ("LOGIN",), CUSTOMER, filt=_login_failed),
    Feat("f.mins_since_login", "mins_since", ("LOGIN",), CUSTOMER, filt=_login_ok),
    Feat("f.mins_since_out", "mins_since", OUT4, ACCOUNT),
    Feat("f.mins_since_reset", "mins_since", ("PASSWORD_RESET",), CUSTOMER),
    Feat("f.mins_since_sim_swap", "mins_since", ("SIM_SWAP",), CUSTOMER),
    Feat("f.new_device", "last", ("DEVICE_CHANGE",), CUSTOMER, value="new_device_id"),
    Feat("f.out_cnt_60m", "count", OUT4, ACCOUNT, 60),
    *[Feat(f"f.out_count_{n}m", "count", OUT4, ACCOUNT, n) for n in (10, 15, 20, 25, 30)],
    Feat("f.out_new_sum_90m", "sum", ("TRANSFER",), ACCOUNT, 90, False, "amount", _payee_never_paid),
    Feat("f.out_sum_30m_inc", "sum", OUT4, ACCOUNT, 30, True, "amount"),
    *[Feat(f"f.out_sum_{n}m", "sum", OUT4, ACCOUNT, n, False, "amount") for n in (15, 30, 60, 90)],
    Feat("f.payers_60m", "distinct", ("TRANSFER",), PAYEE, 60, False, "account_id"),
    Feat("f.senders_15m", "distinct", ("TRANSFER",), PAYEE, 15, True, "account_id"),
    Feat("f.senders_to_cp_60m", "distinct", ("TRANSFER",), PAYEE, 60, True, "account_id"),
    Feat("f.small_card_10m", "count", ("CARD_TXN",), CARD, 10, filt=_amount_at_most_100),
    Feat("f.tr_max_60m", "max", ("TRANSFER",), ACCOUNT, 60, False, "amount"),
]

FEATURES: dict[str, Feat] = {f.name: f for f in _FEATS}


@dataclass
class Rec:
    """One processed event in a night's history."""
    seq: int
    type: str
    t: int  # epoch seconds of ts
    ev: dict


def compute(f: Feat, cur_ev: dict, cur_t: int, history: list[Rec]):
    """Value of feature f for the current event, or MISSING."""
    ck = get_path(cur_ev, f.key)
    if ck is MISSING:
        return MISSING
    ckey = jkey(ck)

    def qualifies(ev: dict, typ: str) -> bool:
        if typ not in f.types:
            return False
        k = get_path(ev, f.key)
        if k is MISSING or jkey(k) != ckey:
            return False
        return f.filt is None or f.filt(ev)

    if f.kind in ("last", "mins_since"):
        for rec in reversed(history):
            if qualifies(rec.ev, rec.type):
                if f.kind == "mins_since":
                    return (cur_t - rec.t) // 60
                return get_path(rec.ev, f.value)  # MISSING if that event has no value
        return MISSING

    lo = cur_t - f.window * 60
    selected = [r.ev for r in history if lo <= r.t <= cur_t and qualifies(r.ev, r.type)]
    if f.include_current and qualifies(cur_ev, cur_ev.get("type")):
        selected.append(cur_ev)

    if f.kind == "count":
        return len(selected)
    if f.kind == "sum":
        return sum(a for ev in selected if is_int(a := get_path(ev, f.value)))
    if f.kind == "distinct":
        return len({jkey(v) for ev in selected if (v := get_path(ev, f.value)) is not MISSING})
    if f.kind == "max":
        vals = [a for ev in selected if is_int(a := get_path(ev, f.value))]
        return max(vals) if vals else MISSING
    raise ValueError(f"unknown feature kind {f.kind}")
