from dataclasses import dataclass
from enum import StrEnum


class Defect(StrEnum):
    MAX_PAGE_ERROR = "BKS-01"
    MISSING_AUTHOR = "BKS-02"
    STRING_PRICE = "BKS-03"
    EMPTY_TITLE_ACCEPTED = "BKS-04"
    PRICE_NOT_SAVED = "BKS-05"
    BOOK_NOT_DELETED = "BKS-06"
    WRONG_ORDER_STATUS = "BKS-07"
    VALID_KEY_REJECTED = "BKS-08"
    REPEATED_PAGE = "BKS-09"
    ORDER_NOT_SAVED = "BKS-10"
    WRONG_MEDIA_TYPE = "BKS-11"
    SLOW_BOOK = "BKS-12"
    SHIPPING_REQUIRED = "BKS-13"
    EMPTY_SUBTITLE_ERROR = "BKS-14"
    UNDOCUMENTED_USER_FIELD = "BKS-15"
    PAGE_LIMIT_REDUCED = "BKS-16"


# The v2 entries mark v1 requests affected by an intentional compatibility break.
DEFECT_VARIANTS = dict.fromkeys(Defect, "defective") | {
    Defect.SHIPPING_REQUIRED: "v2",
    Defect.PAGE_LIMIT_REDUCED: "v2",
}


@dataclass(frozen=True)
class Defects:
    variant: str
    markers: bool

    def active(self, defect: Defect) -> bool:
        return DEFECT_VARIANTS[defect] == self.variant

    def headers(self, defect: Defect | None) -> dict[str, str]:
        if self.markers and defect is not None and self.active(defect):
            return {"X-Demo-Defect": defect.value}
        return {}
