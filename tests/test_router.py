import pytest

from app.router import LARGE, SMALL, pick_route


@pytest.mark.parametrize("prompt", ["What is Redis?", "x" * 500])
def test_short_simple_prompts_go_to_the_small_model(prompt):
    assert pick_route(prompt) == SMALL


@pytest.mark.parametrize("prompt", ["Explain Redis", "please DEBUG this", "x" * 501])
def test_long_or_hard_prompts_go_to_the_large_model(prompt):
    assert pick_route(prompt) == LARGE
