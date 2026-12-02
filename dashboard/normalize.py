from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Iterable

START_YEAR = 2018

_DISTANCE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(км|м)(?:\b|\.)", re.IGNORECASE)
_RELAY_DISTANCE_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*[хx×]\s*(\d+(?:[.,]\d+)?)\s*(км|м)(?:\b|\.)",
    re.IGNORECASE,
)
_AGE_CATEGORY_RE = re.compile(
    r"\s*\((?:[^()]*(?:[MFЖМ]\s*\d|муж|жен)[^()]*)\)", re.IGNORECASE
)
_TEAM_NUMBER_RE = re.compile(r"(?:\s*(?:№|#|-|–|—)?\s*\d+)$")
_EMPTY_CLUBS = {
    "",
    "-",
    "—",
    "–",
    "нет",
    "нет клуба",
    "no club",
    "нет клуба/no club",
    "н/д",
    "н.д.",
    "отсутствует",
    "личный зачет",
    "личный зачёт",
}


def clean_text(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace("\xa0", " ").replace("\u202f", " ").split())


def fold(value: object) -> str:
    text = unicodedata.normalize("NFKC", clean_text(value)).casefold().replace("ё", "е")
    text = text.replace("«", '"').replace("»", '"').replace("“", '"').replace("”", '"')
    text = re.sub(r"[‐‑‒–—]", "-", text)
    text = re.sub(r"\s*([/+#-])\s*", r"\1", text)
    return re.sub(r"\s+", " ", text).strip(" .")


def club_key(value: object) -> str | None:
    text = fold(value)
    if text in _EMPTY_CLUBS or not re.search(r"[\wа-я]", text, re.IGNORECASE):
        return None
    return text


def stable_id(prefix: str, value: str, length: int = 16) -> str:
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}_{digest}"


class ClubNormalizer:
    def __init__(self, aliases_path: Path | None = None) -> None:
        self.aliases: dict[str, str] = {}
        if aliases_path and aliases_path.exists():
            raw = json.loads(aliases_path.read_text(encoding="utf-8"))
            for canonical, variants in raw.items():
                canonical_key = club_key(canonical)
                if canonical_key:
                    self.aliases[canonical_key] = canonical_key
                for variant in variants:
                    key = club_key(variant)
                    if key and canonical_key:
                        self.aliases[key] = canonical_key
        self.variants: dict[str, Counter[str]] = {}

    def normalize(self, value: object) -> tuple[str | None, str | None]:
        key = club_key(value)
        if key is None:
            return None, None
        key = self.aliases.get(key, key)
        display = clean_text(value)
        self.variants.setdefault(key, Counter())[display] += 1
        return stable_id("club", key), key

    def rows(self) -> list[tuple[str, str, str]]:
        result = []
        for club_id, key in ((stable_id("club", key), key) for key in self.variants):
            variants = self.variants[key]
            display = min(
                variants,
                key=lambda value: (-variants[value], len(value), value.casefold()),
            )
            result.append((club_id, display, key))
        return sorted(result, key=lambda row: row[2])


def team_name(value: object) -> str:
    text = clean_text(value)
    previous = None
    while previous != text:
        previous = text
        text = _TEAM_NUMBER_RE.sub("", text).strip()
    return text or clean_text(value)


def parse_distance(label: object, stored_km: object = None) -> float | None:
    text = clean_text(label)
    relay = _RELAY_DISTANCE_RE.search(text)
    if relay is not None:
        legs = float(relay.group(1).replace(",", "."))
        leg_distance = float(relay.group(2).replace(",", "."))
        if relay.group(3).casefold() == "м":
            leg_distance /= 1000
        return legs * leg_distance
    if isinstance(stored_km, (int, float)) and not isinstance(stored_km, bool):
        if 0 < float(stored_km) < 1000:
            return float(stored_km)
    match = _DISTANCE_RE.search(text)
    if match is None:
        return None
    value = float(match.group(1).replace(",", "."))
    return value if match.group(2).casefold() == "км" else value / 1000


def distance_key(kilometers: float | None) -> str:
    if kilometers is None or kilometers <= 0:
        return "unknown"
    if 20.5 <= kilometers <= 21.5:
        return "21.1"
    if 41.5 <= kilometers <= 42.7:
        return "42.2"
    if 1.55 <= kilometers <= 1.65:
        return "1.609"
    if kilometers < 1:
        return f"{kilometers:.3f}".rstrip("0").rstrip(".")
    return f"{kilometers:.1f}".rstrip("0").rstrip(".")


def distance_display(key: str) -> str:
    if key == "unknown":
        return "Не указана"
    value = float(key)
    if value < 1:
        meters = int(round(value * 1000))
        return f"{meters} м"
    if abs(value - 1.609) < 0.001:
        return "1 миля"
    if abs(value - 21.1) < 0.001:
        return "21,1 км"
    if abs(value - 42.2) < 0.001:
        return "42,2 км"
    return f"{value:g}".replace(".", ",") + " км"


TRAIL_RACES = ("Кросс «Лисья гора»", "Крылатский трейл")
KEY_DISTANCE_GROUPS = ("5", "10", "15", "21.1", "42.2")


def distance_group(kilometers: float | None, race_title: str | None = None) -> str:
    if kilometers is None or kilometers <= 0:
        return "unknown"
    if kilometers <= 1:
        return "speed"
    if race_title in TRAIL_RACES and kilometers in (2, 4, 6, 8):
        return "trail"
    key = distance_key(kilometers)
    if key in KEY_DISTANCE_GROUPS:
        return key
    return "other"


def classify_kind(discipline: object, total: int, with_age: int, with_gender: int) -> str:
    raw = clean_text(discipline).casefold()
    if raw == "relay":
        if total and with_age / total >= 0.8 and with_gender / total >= 0.8:
            return "run"
        return "relay"
    if raw == "walk":
        return "walk"
    if raw == "run":
        return "run"
    return "other"


def stage_of(label: object) -> str:
    text = fold(label)
    if re.search(r"полуфинал|(?:^|\s)1/2(?:\s|$)", text):
        return "semifinal"
    if re.search(r"четвертьфинал|(?:^|\s)1/4(?:\s|$)", text):
        return "quarterfinal"
    if re.search(r"(?<![а-я])финал", text):
        return "final"
    if re.search(r"отбор|квалиф|предварит|забег\s*\d+", text):
        return "qualification"
    return "single"


def base_category(label: object) -> str:
    text = fold(label)
    text = _AGE_CATEGORY_RE.sub("", text)
    text = re.sub(r"\s*\((?:муж\.?|жен\.?|m|f)\)", "", text)
    text = re.sub(r"(?:^|\s)(?:отборочный|квалификационный|предварительный|полуфинал|финал)(?=\s|$)", " ", text)
    text = re.sub(r"\s*[-–—]\s*(?:элитный кластер|любители)$", "", text)
    text = re.sub(r"^\d+(?:[.,]\d+)?\s*(?:км|м)(?:\b|\.)", "", text)
    text = re.sub(r"\bкорпоративная эстафета\b", "", text)
    return re.sub(r"[\s•;,|-]+", " ", text).strip()


def competition_key(
    race_id: int,
    kind: str,
    distance: str,
    category: str,
) -> str:
    return f"{race_id}|{kind}|{distance}|{category}"


def age_band(age: int | None) -> str:
    if age is None:
        return "unknown"
    if age < 18:
        return "under_18"
    if age <= 24:
        return "18_24"
    if age <= 34:
        return "25_34"
    if age <= 44:
        return "35_44"
    if age <= 54:
        return "45_54"
    if age <= 64:
        return "55_64"
    return "65_plus"


def cluster_birth_years(
    observations: Iterable[tuple[int, int, int | None]],
) -> list[tuple[int | None, list[int]]]:
    known = []
    unknown = []
    for result_id, year, age in observations:
        if age is None or not 3 <= age <= 100:
            unknown.append(result_id)
            continue
        known.append((year - age - 1, year - age, result_id))
    known.sort()
    clusters: list[dict[str, object]] = []
    for low, high, result_id in known:
        if clusters and low <= int(clusters[-1]["high"]):
            clusters[-1]["high"] = min(int(clusters[-1]["high"]), high)
            clusters[-1]["low"] = max(int(clusters[-1]["low"]), low)
            clusters[-1]["ids"].append(result_id)  # type: ignore[union-attr]
        else:
            clusters.append({"low": low, "high": high, "ids": [result_id]})
    result = [
        ((int(group["low"]) + int(group["high"])) // 2, group["ids"])
        for group in clusters
    ]
    if unknown:
        if len(result) == 1:
            result[0][1].extend(unknown)
        else:
            result.append((None, unknown))
    return result
