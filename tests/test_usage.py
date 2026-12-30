def get_usage(client, key):
    return client.get("/usage", headers={"X-API-Key": key})


def test_usage_shows_spend_and_what_is_left(client, chat, bucket_of):
    bucket_of(5000)
    chat("hi")
    chat("hi")  # from the cache, so free

    assert get_usage(client, "alice-key").json() == {
        "name": "alice",
        "plan": "free",
        "tokens_per_hour": 5000,
        "tokens_left": 4975,
        "total_requests": 2,
        "total_tokens_used": 25,
    }


def test_usage_only_shows_your_own_key(client, chat):
    chat("hi", key="alice-key")

    assert get_usage(client, "bob-key").json()["total_tokens_used"] == 0


def test_usage_needs_a_key(client):
    assert client.get("/usage").status_code == 401
