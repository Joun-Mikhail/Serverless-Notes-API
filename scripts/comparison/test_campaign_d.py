"""Order of the runs and the stop rule of campaign D (no AWS)."""

from campaign_d import closed_plan, name_of, rate_plan, selected, too_slow_or_failing


def test_closed_loop_runs_alternate_between_the_targets() -> None:
    plan = closed_plan()
    assert len(plan) == 18
    assert [(p["target"], p["clients"], p["rep"]) for p in plan[:2]] == [
        ("serverless", 1, 1), ("server", 1, 1)]
    assert [p["target"] for p in plan[6:8]] == ["server", "serverless"]


def test_fixed_rates_stay_below_the_limit_of_each_target() -> None:
    plan = rate_plan()
    assert sorted({p["rate"] for p in plan if p["target"] == "serverless"}) == [250, 500, 1000, 1500]
    assert sorted({p["rate"] for p in plan if p["target"] == "server"}) == [250, 500]
    assert len(plan) == 18
    assert [p["rate"] for p in plan] == sorted(p["rate"] for p in plan)


def test_stop_rule() -> None:
    ok = {"requests": 1000, "statusCounts": {200: 995, 502: 5}, "latencyFromDueMs": {"p99": 900}}
    assert not too_slow_or_failing(ok)
    assert too_slow_or_failing({**ok, "statusCounts": {200: 980, 0: 20}})
    assert too_slow_or_failing({**ok, "latencyFromDueMs": {"p99": 1001}})
    assert too_slow_or_failing({**ok, "statusCounts": {429: 1000}, "latencyFromDueMs": {"p99": None}})


def test_only_the_named_runs_can_be_repeated() -> None:
    plan = closed_plan() + rate_plan()
    chosen = selected(plan, "serverless-rate1500-r2,serverless-rate1500-r3")
    assert [name_of(p) for p in chosen] == ["serverless-rate1500-r2", "serverless-rate1500-r3"]
    assert selected(plan, "") == plan
