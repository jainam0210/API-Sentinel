from enum import StrEnum


class Defect(StrEnum):
    MISSING_EQUIPMENT = "LBR-01"
    STRING_CAPACITY = "LBR-02"
    SHORT_BOOKING = "LBR-03"
    EMPTY_SCHEDULE = "LBR-04"
    CHANGE_NOT_SAVED = "LBR-05"
    CANCEL_NOT_SAVED = "LBR-06"
    DOUBLE_BOOKING = "LBR-07"
    SLOW_AVAILABILITY = "LBR-08"


def marker(defect: Defect, *, enabled: bool) -> dict[str, str]:
    return {"X-Demo-Defect": defect.value} if enabled else {}
