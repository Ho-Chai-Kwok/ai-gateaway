from typing import Literal, NamedTuple

Size = Literal["small", "large"]


class Route(NamedTuple):
    size: Size  # each provider maps this to one of its own models
    max_tokens: int


SMALL = Route("small", max_tokens=500)
LARGE = Route("large", max_tokens=2000)

HARD_WORDS = ["explain", "analyse", "analyze", "compare", "debug", "step by step", "write code"]


def pick_route(prompt: str) -> Route:
    p = prompt.lower()
    if len(p) > 500 or any(word in p for word in HARD_WORDS):
        return LARGE
    return SMALL
