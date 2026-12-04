"""Photo allocation from the shared Make Free credit budget."""
from dataclasses import dataclass
from datetime import date


MAKE_FREE_CREDITS = 1000
LINE_AI_RESERVE = 160
PHOTO_CREDITS = 3
DEFAULT_ANALYSIS_MONTHLY_LIMIT = (MAKE_FREE_CREDITS - LINE_AI_RESERVE) // PHOTO_CREDITS

@dataclass(frozen=True)
class MakeSnapshot:
    checked_on: date
    resets_on: date
    credits: float
    photos_at_check: int

    @classmethod
    def from_payload(cls, value):
        if not isinstance(value, dict):
            return None
        try:
            checked_on = date.fromisoformat(value["checked_on"])
            resets_on = date.fromisoformat(value["resets_on"])
            credits = float(value["credits"])
            photos = value["photos_at_check"]
        except (KeyError, ValueError, TypeError, OverflowError):
            return None
        if checked_on >= resets_on or not 0 <= credits <= MAKE_FREE_CREDITS or type(photos) is not int or photos < 0:
            return None
        return cls(checked_on, resets_on, credits, photos)


def photo_limit(configured_limit, month, snapshot=None):
    limit = min(configured_limit, DEFAULT_ANALYSIS_MONTHLY_LIMIT)
    if snapshot and month == snapshot.checked_on.strftime("%Y-%m"):
        # Carry over the requests already counted in Make's balance.
        funded = int((snapshot.credits - LINE_AI_RESERVE) // PHOTO_CREDITS)
        limit = min(limit, snapshot.photos_at_check + max(0, funded))
    return limit
