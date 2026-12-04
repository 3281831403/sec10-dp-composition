"""Public smoke tests for the privacy budget accountant."""

from __future__ import annotations

import pytest

from dpbudget import (
    account_state,
    check_budget,
    check_delta,
    check_epsilon,
    check_id,
    check_scope,
    compose,
    evaluate,
    parse_query,
)

QUERY = "id=q1; eps=0.50; delta=0.000001; scope=global"
BATCH = "id=q1; eps=0.50; delta=0.000001; scope=global|id=q2; eps=0.70; delta=0.000002; scope=tenant"


def entry(eps, delta, ident="q", scope="global"):
    return {"id": ident, "eps": eps, "delta": delta, "scope": scope}


def held(stage, reason, state=None):
    return {"verdict": "none", "stage": stage, "reason": reason, "eps": None,
            "delta": None, "state": state}


def test_query_record_is_strict() -> None:
    assert parse_query(QUERY) == {
        "id": "q1",
        "eps": "0.50",
        "delta": "0.000001",
        "scope": "global",
    }
    with pytest.raises(ValueError):
        parse_query(QUERY + "; eps=0.40")
    with pytest.raises(ValueError):
        parse_query(QUERY + "; noise=1")
    with pytest.raises(ValueError):
        parse_query("id=q1; eps=0.50; delta=0.000001")
    with pytest.raises(ValueError):
        parse_query("id=q1; eps=; delta=0.000001; scope=global")
    assert check_id("Q_1") == "q_1"
    for bad in ("1q", "", "a" * 17, "q-1", "q 1"):
        with pytest.raises(ValueError):
            check_id(bad)


def test_epsilon_is_exact() -> None:
    assert check_epsilon("0.50") == 50
    assert check_epsilon("1") == 100
    assert check_epsilon("5.00") == 500
    assert check_epsilon("0.5") == 50
    for bad in ("0", "0.00", "0.123", "5.01", "6", "-0.1", "", "1."):
        with pytest.raises(ValueError):
            check_epsilon(bad)


def test_delta_is_exact() -> None:
    assert check_delta("0.000001") == 1
    assert check_delta("0.000010") == 10
    assert check_delta("0") == 0
    assert check_delta("0.000000") == 0
    for bad in ("0.0000001", "0.000011", "0.1", "", "-0.000001"):
        with pytest.raises(ValueError):
            check_delta(bad)


def test_composition_and_budget_boundaries() -> None:
    batch = [entry(50, 1), entry(70, 2)]
    assert compose(batch, "sequential") == {"eps": 120, "delta": 3}
    assert compose(batch, "parallel") == {"eps": 70, "delta": 2}
    assert check_budget(200, 5, 200, 10) == "ok"
    assert check_budget(0, 10, 200, 10) == "ok"
    assert check_budget(201, 0, 200, 10) == "deny"
    assert check_budget(0, 11, 200, 10) == "deny"
    with pytest.raises(ValueError):
        check_budget(-1, 0, 200, 10)
    with pytest.raises(ValueError):
        compose(batch, "hybrid")
    assert check_scope("Tenant") == "tenant"
    with pytest.raises(ValueError):
        check_scope("world")


def test_state_machine_and_pipeline() -> None:
    assert account_state("open", "spend") == "tight"
    assert account_state("tight", "spend") == "exhausted"
    assert account_state("tight", "release") == "open"
    for event in ("spend", "release"):
        with pytest.raises(ValueError):
            account_state("exhausted", event)
    with pytest.raises(ValueError):
        account_state("open", "release")
    ctx = {"mode": "sequential", "cap_eps": 200, "cap_delta": 10,
           "state": "open", "event": "spend"}
    assert evaluate(BATCH, ctx) == {
        "verdict": "allow",
        "stage": "settle",
        "reason": "",
        "eps": 120,
        "delta": 3,
        "state": "tight",
    }
    tight = {"mode": "sequential", "cap_eps": 100, "cap_delta": 10,
             "state": "open", "event": "spend"}
    assert evaluate(BATCH, tight) == held("budget", "over_budget", state="open")
    bad = {"mode": "sequential", "cap_eps": 200, "cap_delta": 10,
           "state": "open", "event": "release"}
    assert evaluate(BATCH, bad) == held("state", "bad_transition", state="open")