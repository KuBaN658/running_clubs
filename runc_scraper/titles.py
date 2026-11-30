from __future__ import annotations

import re

_SPONSOR_RE = re.compile(r"(?:СберПрайм|Ак\s+Барс\s+Банк|Абсолют)\s*", re.IGNORECASE)
_DISTANCE_SUFFIX_RE = re.compile(r"\s+\d+(?:[.,]\d+)?\s*км\s*$", re.IGNORECASE)
_YEAR_SUFFIX_RE = re.compile(r"\s+(?:19|20)\d{2}\s*$")
_CANONICAL_TITLES = (
    "Московский марафон",
    "Московский полумарафон",
    "Казанский марафон",
    "Марафон «Белые Ночи»",
    "Cтуденческая эстафета в рамках Московского Марафона",
    "Cтуденческая эстафета в рамках Московского полумарафона",
    "Cтуденческая эстафета в рамках марафона «Белые ночи»",
    "Кросс «Лисья гора»",
    "Соревнования «Скорость»",
)


def _clean(title: str) -> str:
    return " ".join(title.replace("\xa0", " ").replace("\u202f", " ").split())


def _title_key(title: str) -> str:
    key = _clean(title).casefold().replace("ё", "е")
    return re.sub(r'["«»_]', "", key)


_CANONICAL_BY_KEY = {_title_key(title): title for title in _CANONICAL_TITLES}
_CANONICAL_BY_KEY[_title_key("Cтуденческая эстафета в рамках марафон «Белые ночи»")] = (
    "Cтуденческая эстафета в рамках марафона «Белые ночи»"
)


def normalize_race_title(title: str) -> str:
    normalized = _SPONSOR_RE.sub("", _clean(title))
    normalized = _DISTANCE_SUFFIX_RE.sub("", normalized)
    normalized = _YEAR_SUFFIX_RE.sub("", normalized)
    normalized = _clean(normalized)
    return _CANONICAL_BY_KEY.get(_title_key(normalized), normalized)
