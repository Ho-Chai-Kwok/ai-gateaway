from typing import Literal, NamedTuple

from app.settings import settings

PlanName = Literal["free", "pro"]


class Plan(NamedTuple):
    tokens_per_hour: int


PLANS: dict[PlanName, Plan] = {
    "free": Plan(settings.free_tokens_per_hour),
    "pro": Plan(settings.pro_tokens_per_hour),
}
