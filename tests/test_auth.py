import sys

import pytest

from app import keys, main


def test_a_created_key_works_until_it_is_revoked(chat, run):
    key = run(main.api_keys.create, "carol", "free")
    assert chat("hi", key=key).status_code == 200

    assert run(main.api_keys.revoke, key) is True
    assert chat("hi", key=key).status_code == 401
    assert run(main.api_keys.revoke, key) is False


def test_redis_never_stores_the_key_itself(r, run):
    key = run(main.api_keys.create, "carol", "free")

    stored = [name + str(r.hgetall(name)) for name in r.keys("key:*")]

    assert len(stored) == 1
    assert key not in stored[0]


@pytest.mark.parametrize(("plan", "tokens"), [("free", 5000), ("pro", 50_000)])
def test_the_plan_sets_the_budget(chat, plan, tokens, run):
    key = run(main.api_keys.create, "carol", plan)

    # The mock provider uses 25 tokens
    assert chat("hi", key=key).json()["tokens_left"] == pytest.approx(tokens - 25, abs=20)


def test_two_keys_with_the_same_name_have_separate_budgets(chat, run):
    first, second = (run(main.api_keys.create, "carol", "free") for _ in range(2))

    chat("one", key=first)

    assert chat("two", key=second).json()["tokens_left"] == pytest.approx(5000 - 25, abs=20)


def test_command_line_creates_a_working_key(chat, monkeypatch, capsys, run):
    monkeypatch.setattr(sys, "argv", ["keys", "create", "carol", "--plan", "pro"])
    keys.main()

    key = capsys.readouterr().out.strip()
    assert run(main.api_keys.find, key)[1:] == ("carol", "pro")
