"""How many calls go to one model server at a time: the admission rule as a pure part, and the
limiter that holds a slot around a call. Nothing here waits or starts a thread; a call that would
have to wait is never made."""

from __future__ import annotations

import pytest

from app.services.endpoint_limits import EndpointLimiter, EndpointSlots, endpoint_key

LOCAL = "http://llm.example.com:8080/v1"


def test_a_model_server_admits_calls_up_to_its_limit() -> None:
    slots = EndpointSlots()
    key = endpoint_key(LOCAL)
    assert [slots.admit(key, 2) for _ in range(3)] == [True, True, False]
    assert slots.in_use(key) == 2
    slots.release(key)
    assert slots.admit(key, 2) is True
    assert slots.admit(key, 2) is False


def test_each_model_server_has_slots_of_its_own() -> None:
    slots = EndpointSlots()
    assert slots.admit(endpoint_key(LOCAL), 1) is True
    assert slots.admit(endpoint_key(LOCAL), 1) is False
    assert slots.admit(endpoint_key("https://api.example.com/v1"), 1) is True


def test_no_limit_admits_every_call_and_still_counts_it() -> None:
    slots = EndpointSlots()
    key = endpoint_key(LOCAL)
    assert all(slots.admit(key, 0) for _ in range(50))
    assert slots.in_use(key) == 50


def test_a_released_slot_leaves_no_count_behind() -> None:
    slots = EndpointSlots()
    key = endpoint_key(LOCAL)
    slots.admit(key, 1)
    slots.release(key)
    slots.release(key)
    assert slots.in_use(key) == 0
    assert slots.admit(key, 1) is True


def test_the_key_names_the_server_not_the_path() -> None:
    """Agents that point at one server through different paths or spellings share its slots."""
    assert endpoint_key("http://LLM.example.com:8080/v1/") == endpoint_key(LOCAL)
    assert endpoint_key("http://llm.example.com:8080") == endpoint_key(LOCAL)
    assert endpoint_key("https://api.example.com/v1") == endpoint_key("https://api.example.com:443")
    assert endpoint_key("http://llm.example.com:8081/v1") != endpoint_key(LOCAL)
    assert endpoint_key("https://llm.example.com:8080/v1") != endpoint_key(LOCAL)


def test_a_call_holds_a_slot_while_it_runs_and_gives_it_back() -> None:
    limiter = EndpointLimiter()
    with limiter.slot(LOCAL, 4):
        assert limiter.in_use(LOCAL) == 1
        with limiter.slot("http://llm.example.com:8080/other", 4):
            assert limiter.in_use(LOCAL) == 2
    assert limiter.in_use(LOCAL) == 0


def test_a_call_that_raises_gives_its_slot_back() -> None:
    limiter = EndpointLimiter()
    with pytest.raises(RuntimeError), limiter.slot(LOCAL, 1):
        raise RuntimeError("the call failed")
    assert limiter.in_use(LOCAL) == 0
