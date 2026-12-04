"""Dated Make Free credit balance from the organization dashboard."""
from dataclasses import dataclass
from datetime import date


MAKE_FREE_CREDITS = 1000

@dataclass(frozen=True)
class MakeSnapshot:
    checked_on: date
    resets_on: date
    credits: float

    @classmethod
    def from_payload(cls, value):
        if not isinstance(value, dict):
            return None
        try:
            checked_on = date.fromisoformat(value["checked_on"])
            resets_on = date.fromisoformat(value["resets_on"])
            credits = float(value["credits"])
        except (KeyError, ValueError, TypeError, OverflowError):
            return None
        if checked_on >= resets_on or not 0 <= credits <= MAKE_FREE_CREDITS:
            return None
        return cls(checked_on, resets_on, credits)
