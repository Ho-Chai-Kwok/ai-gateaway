import json
import logging

import pytest
from conftest import FakeProvider

from app.logs import JsonFormatter


@pytest.fixture
def log_lines():
    """The gateway's log lines, as the JSON it would print."""
    lines = []

    class Collect(logging.Handler):
        def emit(self, record):
            lines.append(json.loads(self.format(record)))

    handler = Collect()
    handler.setFormatter(JsonFormatter())
    logging.getLogger("app").addHandler(handler)
    yield lines
    logging.getLogger("app").removeHandler(handler)


def test_every_line_of_a_request_has_its_id(chat, use_providers, log_lines):
    use_providers(FakeProvider("first", fails=True), FakeProvider("second"))

    resp = chat("hi")

    assert [line["message"] for line in log_lines] == [
        "Provider first failed: down",
        "chat answered",
        "request",
    ]
    assert {line["request_id"] for line in log_lines} == {resp.headers["X-Request-ID"]}


def test_each_request_gets_a_new_id(chat):
    assert chat("hi").headers["X-Request-ID"] != chat("hi").headers["X-Request-ID"]


def test_prompts_and_keys_are_not_logged(chat, log_lines):
    chat("my secret prompt", key="alice-key")

    text = json.dumps(log_lines)
    assert "my secret prompt" not in text
    assert "alice-key" not in text


def test_exceptions_stay_on_one_json_line(chat, use_providers, log_lines):
    use_providers(FakeProvider(fails=True))

    chat("hi")

    failed = next(line for line in log_lines if line["message"] == "LLM call failed")
    assert "ProviderError" in failed["exception"]
