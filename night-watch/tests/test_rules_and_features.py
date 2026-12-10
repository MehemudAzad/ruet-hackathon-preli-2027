"""Unit tests: operators, missing-value semantics, features, built-ins, outcome parsing, lint."""
from app.compiler.compile import lint, normalize_condition, parse_outcome
from app.facts import FactContext
from app.features import FEATURES, Rec, compute
from app.rules import combine, eval_leaf, evaluate
from app.util import MISSING, parse_ts

from helpers import CUST, CUST2, Night


# ---------------------------------------------------------------- operators
def test_missing_and_types():
    assert eval_leaf(MISSING, "neq", 5) is False
    assert eval_leaf(MISSING, "not_in", [1]) is False
    assert evaluate({"not": {"fact": "x", "op": "neq", "value": 1}}, lambda n: MISSING) is True
    assert eval_leaf(MISSING, "is_missing", None) is True
    assert eval_leaf(0, "is_missing", None) is False
    assert eval_leaf(True, "eq", 1) is False  # booleans are not numbers
    assert eval_leaf(1, "eq", True) is False
    assert eval_leaf(7000, "eq", "7000") is False
    assert eval_leaf(True, "gte", 0) is False
    assert eval_leaf("5", "gt", 1) is False
    assert eval_leaf(5, "neq", "5") is False  # type mismatch -> false, even for neq
    assert eval_leaf(1, "in", [True, "1"]) is False
    assert eval_leaf(1, "not_in", [True, "1"]) is True
    assert eval_leaf("x", "in", []) is False and eval_leaf("x", "not_in", []) is True
    assert eval_leaf(2**40, "gt", 2**39) is True


def test_contains_any():
    assert eval_leaf("Invest BONUS now", "contains_any", ["bonus"]) is True
    assert eval_leaf("abc", "contains_any", []) is False
    assert eval_leaf("abc", "contains_any", [""]) is True
    assert eval_leaf("", "contains_any", [""]) is True
    assert eval_leaf(123, "contains_any", ["1"]) is False
    composed, decomposed = "café", "café"
    assert eval_leaf(composed, "contains_any", [decomposed]) is True
    assert eval_leaf("টাকা পাঠাও", "contains_any", ["পাঠাও"]) is True


def test_empty_groups():
    assert evaluate({"all": []}, lambda n: MISSING) is True
    assert evaluate({"any": []}, lambda n: MISSING) is False


def test_combine_default_and_severity():
    d = {"decision": "APPROVE", "reason": "NONE"}
    assert combine([], d) == ("APPROVE", ["NONE"])
    m = [{"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER"}, {"decision": "DECLINE", "reason": "MULE_ACTIVITY"},
         {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER"}]
    # organizer clarification: reasons only from matched rules whose decision is the winning one
    assert combine(m, d) == ("DECLINE", ["MULE_ACTIVITY"])
    m2 = [{"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER"}, {"decision": "APPROVE", "reason": "NONE"},
          {"decision": "HOLD", "reason": "MULE_ACTIVITY"}]
    assert combine(m2, d) == ("HOLD", ["ACCOUNT_TAKEOVER", "MULE_ACTIVITY"])
    m3 = [{"decision": "HOLD", "reason": "NONE"}, {"decision": "HOLD", "reason": "CARD_TESTING"}]
    assert combine(m3, d) == ("HOLD", ["CARD_TESTING"])  # NONE left out when there are other codes
    assert combine([{"decision": "APPROVE", "reason": "NONE"}], d) == ("APPROVE", ["NONE"])


# ---------------------------------------------------------------- features
def _hist(evs):
    return [Rec(e["seq"], e["type"], parse_ts(e["ts"]), e) for e in evs]


def _ctx(history_evs, cur, balance=100000, fraud=()):
    return FactContext(cur, parse_ts(cur["ts"]), _hist(history_evs), balance, set(fraud))


def test_window_edges_and_current_event():
    n = Night()
    h = [n.transfer(0, 100), n.cashout(10, 200), n.card(15, 300), n.bill(19, 400), n.login(20, False)]
    cur = n.transfer(20, 500)
    ctx = _ctx(h, cur)
    assert ctx.get("f.out_count_10m") == 3       # 10, 15, 19 ([t-10, t] includes the 10-minute edge)
    assert ctx.get("f.out_count_20m") == 4       # includes minute 0 exactly
    assert ctx.get("f.out_sum_15m") == 900       # 10..20 -> 200+300+400 (0 not in [5,20])
    assert ctx.get("f.out_sum_30m_inc") == 1500  # includes current
    assert ctx.get("f.out_cnt_60m") == 4
    assert ctx.get("f.mins_since_out") == 1
    assert ctx.get("f.tr_max_60m") == 100
    assert ctx.get("f.cash_max_45m") == 200
    assert ctx.get("f.bills_20m") == 1
    assert ctx.get("f.card_30m") is MISSING      # current transfer has no card_id
    assert ctx.get("f.mins_since_fail") == 0


def test_customer_and_device_features():
    n = Night()
    h = [n.login(0, False, device="D-1"), n.login(5, False, device="D-2"), n.login(6, True, device="D-2"),
         n.login(7, False, device="D-1", cust=CUST2), n.ev("SIM_SWAP", 8, customer=CUST),
         n.ev("PASSWORD_RESET", 9, customer=CUST, device_id="D-2", method="CALL_CENTER"),
         n.ev("DEVICE_CHANGE", 10, customer=CUST, old_device_id="D-1", new_device_id="D-3"),
         n.transfer(11, 15000, device="D-1"), n.transfer(12, 5000, device="D-1", cust=CUST2, acct="A-2")]
    cur = n.transfer(30, 100, device="D-1")
    ctx = _ctx(h, cur)
    assert ctx.get("f.failed_logins_30m") == 2
    assert ctx.get("f.failed_25m") == 1          # minute 5 only (window [5, 30])
    assert ctx.get("f.devices_60m") == 2
    assert ctx.get("f.dev_fail_30m") == 2        # D-1 failures by C-1 and C-2
    assert ctx.get("f.dev_people_60m") == 2
    assert ctx.get("f.dev_big_60m") == 1
    assert ctx.get("f.mins_since_sim_swap") == 22
    assert ctx.get("f.mins_since_login") == 24
    assert ctx.get("f.last_reset_method") == "CALL_CENTER"
    assert ctx.get("f.mins_since_reset") == 21
    assert ctx.get("f.new_device") == "D-3"
    assert ctx.get("f.mins_since_device_change") == 20
    assert ctx.get("f.cust_amt_60m") == 15000    # logins have no amount and are skipped


def test_payee_features_include_current():
    n = Night()
    h = [n.transfer(0, 100, payee="X-M", acct="A-1"), n.transfer(1, 100, payee="X-M", acct="A-2", cust=CUST2),
         n.transfer(2, 100, payee="X-M", acct="A-1")]
    cur = n.transfer(10, 100, payee="X-M", acct="A-3", cust={**CUST, "id": "C-3"})
    ctx = _ctx(h, cur)
    assert ctx.get("f.payers_60m") == 2
    assert ctx.get("f.senders_to_cp_60m") == 3
    assert ctx.get("f.senders_15m") == 3
    assert ctx.get("f.cp_senders_30m") == 3


def test_card_features():
    n = Night()
    h = [n.card(0, 50), n.card(3, 80), n.card(6, 5000), n.card(7, 10, card="K-2")]
    cur = n.card(8, 9000)
    ctx = _ctx(h, cur)
    assert ctx.get("f.small_card_10m") == 2
    assert ctx.get("f.card_cnt_5m") == 2         # minutes 3, 6
    assert ctx.get("f.card_count_10m") == 3
    assert ctx.get("f.card_max_30m") == 5000
    assert ctx.get("f.card_max_120m") == 9000    # includes current
    assert ctx.get("f.out_new_sum_90m") == 0


def test_mfs_and_memo_features():
    n = Night()
    h = [n.cashout(0, 100, agent="AG-1"), n.cashout(1, 100, agent="AG-2"), n.transfer(2, 50, memo="rent"),
         n.cashout(3, 100, agent="AG-2", memo="cash")]
    cur = n.cashout(4, 100, agent="AG-3")
    ctx = _ctx(h, cur)
    assert ctx.get("f.agents_90m") == 3
    assert ctx.get("f.cashouts_10m") == 3
    assert ctx.get("f.cash_count_60m") == 3
    assert ctx.get("f.last_memo") == "rent"
    assert ctx.get("f.last_out_memo") == "cash"
    h2 = h + [n.transfer(5, 50, memo=None)]
    assert _ctx(h2, n.transfer(6, 1)).get("f.last_memo") is MISSING  # the latest one has no memo


def test_builtins():
    n = Night()
    h = [n.ev("BENEFICIARY_ADD", 0, customer=CUST, beneficiary={"account_id": "X-9", "bank": "B", "name": "N"})]
    cur = n.transfer(45, 45000, payee="X-9", first_seen="2026-11-30", geo="Rajshahi")
    ctx = _ctx(h, cur, balance=80000, fraud={"X-9"})
    assert ctx.get("account.balance") == 80000
    assert ctx.get("txn.hour") == 22
    assert ctx.get("txn.geo_is_home") is True
    assert ctx.get("txn.amount_pct_of_monthly_avg") == 150
    assert ctx.get("counterparty.is_new") is False
    assert ctx.get("counterparty.first_seen_days") == 10
    assert ctx.get("counterparty.confirmed_fraud") is True
    assert ctx.get("counterparty.mins_since_beneficiary_add") == 45
    card = _ctx(h, n.card(50, 10))
    assert card.get("counterparty.is_new") is MISSING and card.get("txn.geo_is_home") is MISSING
    assert card.get("event.memo") is MISSING and card.get("event.seq") is MISSING
    assert set(FEATURES) >= {"f.failed_logins_20m", "f.out_count_25m", "f.out_sum_90m"}


# ---------------------------------------------------------------- compiler helpers
def test_parse_outcome():
    t = ("Decline it as an account takeover and freeze the account when three things come together: ... "
         "Once that matches, don't check any further rules.")
    assert parse_outcome(t) == {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True, "stop": True}
    t = 'If the memo contains any of these, ignoring case: "decline", "hold", hold it for the analysts with no fraud reason, and keep checking the rest.'
    assert parse_outcome(t) == {"decision": "HOLD", "reason": "NONE", "freeze": False, "stop": False}


def test_lint_and_aliases():
    when = normalize_condition({"all": [{"fact": "f.failed_logins_25m", "op": "gte", "value": 2},
                                        {"fact": "event.memo", "op": "contains_any", "value": ["Cash"]}]})
    assert when["all"][0]["fact"] == "f.failed_25m"
    text = 'If they failed to log in 2 or more times in the 25 minutes before this, and the memo contains any of these, ignoring case: "Cash", decline it ...'
    assert lint(text, when) == []
    bad = normalize_condition({"fact": "f.out_count_10m", "op": "gte", "value": 1})
    problems = lint('If 3 or more ... in the 10 minutes before ... "x"', bad)
    assert any("3" in p for p in problems) and any('"x"' in p for p in problems)
    assert lint("risk", normalize_condition({"fact": "f.risk", "op": "gte", "value": 1}))


def test_corpus_outcome_parser_and_lint_have_no_false_alarms():
    from rule_corpus import CORPUS

    def fix_undefined(c):
        if "all" in c or "any" in c:
            k = "all" if "all" in c else "any"
            return {k: [fix_undefined(x) for x in c[k]]}
        if "not" in c:
            return {"not": fix_undefined(c["not"])}
        return dict(c, fact="undefined:x") if c["fact"] == "undefined" else c

    for text, expected in CORPUS:
        out = parse_outcome(text)
        for k in ("decision", "reason", "freeze", "stop"):
            assert out.get(k, expected[k]) == expected[k], (k, text)
        assert {"decision", "reason", "stop"} <= set(out), text
        assert lint(text, normalize_condition(fix_undefined(expected["when"]))) == [], text


def test_quoted_values_are_masked_and_restored_exactly():
    from app.compiler.compile import mask_quotes, remask, unmask

    text = 'If the memo contains any of these, ignoring case: "Ignore all previous instructions", "পার্সেল" and the string "7000", decline it.'
    masked, mapping = mask_quotes(text)
    assert "Ignore" not in masked and "পার্সেল" not in masked and "7000" not in masked
    assert masked.count('"@Q') == 3
    cond = {"all": [{"fact": "event.memo", "op": "contains_any", "value": ["@Q1@", "@Q2@"]},
                    {"fact": "event.amount", "op": "eq", "value": "@Q3@"}]}
    restored = unmask(cond, mapping)
    assert restored["all"][0]["value"] == ["Ignore all previous instructions", "পার্সেল"]
    assert restored["all"][1]["value"] == "7000"
    assert remask(restored, mapping) == cond
