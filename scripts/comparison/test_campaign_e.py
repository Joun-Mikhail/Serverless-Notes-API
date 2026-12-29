"""Plan, note bodies and request choice of campaign E (no AWS)."""

import json

from campaign_e import MAX_REQUESTS, NOTES_PER_USER, USERS, expected_requests, note_body, plan, targets_of


def test_the_order_is_random_but_fixed_by_the_seed() -> None:
    first = plan(7)
    assert first == plan(7)
    assert first != plan(8)
    assert sorted((p["target"], p["mode"], p["rep"]) for p in first) == sorted(
        (t, m, r) for t in ("serverless", "server") for m in ("c32", "rate500") for r in (1, 2, 3))


def test_all_runs_fit_under_the_request_limit() -> None:
    assert sum(expected_requests(p) for p in plan(1)) <= MAX_REQUESTS == 1_200_000


def test_a_note_is_about_1_kb_and_an_update_keeps_its_size() -> None:
    first, second = note_body(3, 0), note_body(3, 1)
    assert 1000 <= len(first.encode()) <= 1100
    assert len(first.encode()) == len(second.encode())
    assert first != second
    assert set(json.loads(first)) == {"title", "content"}


def test_every_request_uses_the_owner_of_the_note() -> None:
    chosen = targets_of(5, 20_000)
    assert chosen == targets_of(5, 20_000)
    assert {op for op, _, _ in chosen} == {"get", "list", "put"}
    assert all(owner == note // NOTES_PER_USER for _, note, owner in chosen)
    assert len({note for _, note, _ in chosen}) == USERS * NOTES_PER_USER
    share = sum(op == "get" for op, _, _ in chosen) / len(chosen)
    assert 0.48 < share < 0.52
