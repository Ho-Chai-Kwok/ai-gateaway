from typing import NamedTuple

from app.settings import settings


class Route(NamedTuple):
    model: str
    max_tokens: int


SMALL = Route(settings.small_model, max_tokens=500)
LARGE = Route(settings.large_model, max_tokens=2000)

HARD_WORDS = ["explain", "analyse", "analyze", "compare", "debug", "step by step", "write code"]


def pick_route(prompt: str) -> Route:
    p = prompt.lower()
    if len(p) > 500 or any(word in p for word in HARD_WORDS):
        return LARGE
    return SMALL
