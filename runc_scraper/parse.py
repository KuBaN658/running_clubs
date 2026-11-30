"""HTML parsers for the public results pages."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import unquote, urljoin

from bs4 import BeautifulSoup

from runc_scraper.titles import normalize_race_title

BASE_URL = "https://results.runc.run"
DEFAULT_PAGE_SIZE = 10

_MONTHS = {
    "января": 1,
    "февраля": 2,
    "марта": 3,
    "апреля": 4,
    "мая": 5,
    "июня": 6,
    "июля": 7,
    "августа": 8,
    "сентября": 9,
    "октября": 10,
    "ноября": 11,
    "декабря": 12,
}

_GENDER = {
    "М": "M",
    "м": "M",
    "M": "M",
    "m": "M",
    "Ж": "F",
    "ж": "F",
    "F": "F",
    "f": "F",
    "W": "F",
    "w": "F",
}

_EMPTY = {"", "-", "—", "–"}
_DATE_RE = re.compile(
    r"(\d{1,2})(?:\s*[-–—]\s*(\d{1,2}))?\s+([а-яё]+)\s+(\d{4})",
    re.IGNORECASE,
)
_COUNTRY_RE = re.compile(
    r"^(?P<country>.*?),\s*(?P<gender>[МмMmЖжFfWw])\s*(?P<age>\d{1,3})?$"
)
_DISTANCE_ID_RE = re.compile(r"/distance/(\d+)/")
_SLUG_RE = re.compile(r"/event/([^/]+)/")
_BIB_RE = re.compile(r"/result/([^/]+)/?")
_KM_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*км", re.IGNORECASE)
_METERS_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*м(?:\b|\.)", re.IGNORECASE)
_RANGE_RE = re.compile(r"\d\s*[-–—]\s*\d")
_CHECKPOINT_KM_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*км", re.IGNORECASE)


@dataclass(frozen=True)
class RaceSummary:
    slug: str
    title: str
    city: str | None
    start_date: str | None
    end_date: str | None
    source_url: str
    distance_label: str | None


@dataclass(frozen=True)
class DistanceInfo:
    source_distance_id: int
    distance_label: str
    distance_km: float | None
    discipline: str


@dataclass(frozen=True)
class EventHeader:
    title: str
    event_date: str | None
    end_date: str | None
    city: str | None
    distances: list[DistanceInfo]


@dataclass(frozen=True)
class FinisherRow:
    bib_number: str
    name: str
    country: str | None
    gender: str | None
    age: int | None
    pace_seconds: int | None
    finish_time_seconds: int | None
    overall_place: int | None


@dataclass(frozen=True)
class FinisherPage:
    rows: list[FinisherRow]
    page_count: int
    participants_count: int | None


@dataclass(frozen=True)
class SplitRow:
    checkpoint: str
    time_seconds: int | None
    pace_seconds: int | None
    overall_place: int | None
    gender_place: int | None
    age_group_place: int | None


@dataclass(frozen=True)
class AthleteCard:
    name: str | None
    country: str | None
    gender: str | None
    age: int | None
    club: str | None
    bib_number: str | None
    finish_time_seconds: int | None
    gun_time_seconds: int | None
    pace_seconds: int | None
    overall_place: int | None
    overall_total: int | None
    gender_place: int | None
    gender_total: int | None
    age_group: str | None
    age_group_place: int | None
    age_group_total: int | None
    gun_place: int | None
    gun_total: int | None
    splits: list[SplitRow]


def clean(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.replace("\xa0", " ").replace("\u202f", " ").split())


def parse_ru_date(text: str) -> tuple[str | None, str | None]:
    match = _DATE_RE.search(clean(text).lower().replace("ё", "е"))
    if match is None:
        return None, None
    month = _MONTHS.get(match.group(3).replace("ё", "е"))
    if month is None:
        return None, None
    year = int(match.group(4))
    start_day = int(match.group(1))
    end_day = int(match.group(2) or start_day)
    start = date(year, month, start_day).isoformat()
    end = date(year, month, end_day).isoformat()
    if start == end:
        return start, None
    return start, end


def parse_clock(text: str) -> int | None:
    raw = clean(text).lower().replace("мин/км", "").strip()
    if not raw or raw in _EMPTY:
        return None
    token = raw.split()[0].rstrip(".")
    parts = token.split(":")
    if parts and "." in parts[-1]:
        parts[-1] = parts[-1].split(".", 1)[0]
    if not parts or not all(part.isdigit() for part in parts):
        return None
    numbers = [int(part) for part in parts]
    if len(numbers) == 1:
        return numbers[0]
    if len(numbers) == 2:
        return numbers[0] * 60 + numbers[1]
    if len(numbers) == 3:
        return numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
    return None


def parse_place(text: str) -> tuple[int | None, int | None]:
    raw = clean(text).replace(" ", "")
    if not raw or raw in _EMPTY:
        return None, None
    match = re.search(r"(\d+)(?:/(\d+))?", raw)
    if match is None:
        return None, None
    total = int(match.group(2)) if match.group(2) else None
    return int(match.group(1)), total


def parse_country_line(text: str) -> tuple[str | None, str | None, int | None]:
    raw = clean(text)
    if not raw or raw in _EMPTY:
        return None, None, None
    match = _COUNTRY_RE.match(raw)
    if match is None:
        return raw, None, None
    country = match.group("country").strip() or None
    age_text = match.group("age")
    age = int(age_text) if age_text else None
    return country, _GENDER[match.group("gender")], age


def parse_distance_label(label: str) -> tuple[float | None, str]:
    text = clean(label)
    lowered = text.lower().replace("ё", "е")
    if "эстафет" in lowered:
        discipline = "relay"
    elif "ходьб" in lowered:
        discipline = "walk"
    elif "трейл" in lowered or "trail" in lowered:
        discipline = "other"
    else:
        discipline = "run"
    if _RANGE_RE.search(text):
        return None, discipline
    kilometers = _KM_RE.findall(lowered)
    meters = _METERS_RE.findall(lowered)
    if len(kilometers) == 1 and not meters:
        return float(kilometers[0].replace(",", ".")), discipline
    if len(meters) == 1 and not kilometers:
        return float(meters[0].replace(",", ".")) / 1000, discipline
    if len(kilometers) + len(meters) != 1:
        return None, discipline
    return None, discipline


def finishers_page_url(slug: str, distance_id: int, page: int, page_size: int = 1000) -> str:
    url = f"{BASE_URL}/event/{slug}/finishers/distance/{distance_id}/"
    if page > 1:
        url += f"page/{page}/"
    if page_size != DEFAULT_PAGE_SIZE:
        url += f"page_size/{page_size}/"
    return url


def result_page_url(slug: str, bib_number: str) -> str:
    return f"{BASE_URL}/event/{slug}/result/{bib_number}/"


def overview_url(slug: str) -> str:
    return f"{BASE_URL}/event/{slug}/overview/"


def parse_race_list(html: str) -> list[RaceSummary]:
    soup = BeautifulSoup(html, "html.parser")
    races: list[RaceSummary] = []
    seen: set[str] = set()
    for anchor in soup.select("a.results-races__item"):
        href = anchor.get("href") or ""
        slug_match = _SLUG_RE.search(href)
        if slug_match is None:
            continue
        slug = unquote(slug_match.group(1))
        if slug in seen:
            continue
        seen.add(slug)
        title = normalize_race_title(
            _text(anchor.select_one(".results-races__item-info-name")) or slug
        )
        start_date, end_date = parse_ru_date(_text(anchor.select_one(".results-races__item-info-date")))
        races.append(
            RaceSummary(
                slug=slug,
                title=title,
                city=_text(anchor.select_one(".results-races__item-info-city")) or None,
                start_date=start_date,
                end_date=end_date,
                source_url=urljoin(BASE_URL, href),
                distance_label=_text(anchor.select_one(".results-races__item-info-distance")) or None,
            )
        )
    return races


def parse_event_page(html: str, fallback_label: str | None = None) -> EventHeader:
    soup = BeautifulSoup(html, "html.parser")
    title = normalize_race_title(
        _text(soup.select_one("h1.header-results-race__heading"))
    )
    start_date, end_date, city, subtitle = _header_meta(
        _text(soup.select_one(".header-results-race__date"))
    )
    distances = _distance_links(soup.select("a.results-distances-nav__link"))
    if not distances:
        label = _subtitle_label(subtitle) or fallback_label or title or "дистанция"
        for anchor in soup.select('a[href*="/finishers/distance/"]'):
            match = _DISTANCE_ID_RE.search(anchor.get("href") or "")
            if match is None:
                continue
            km, discipline = parse_distance_label(label)
            distances.append(
                DistanceInfo(
                    source_distance_id=int(match.group(1)),
                    distance_label=label,
                    distance_km=km,
                    discipline=discipline,
                )
            )
            break
    return EventHeader(
        title=title,
        event_date=start_date,
        end_date=end_date,
        city=city,
        distances=distances,
    )


def parse_finishers_page(html: str) -> FinisherPage:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("div.results-table--race-results")
    rows: list[FinisherRow] = []
    if table is not None:
        for anchor in table.find_all("a", class_="results-table__values", recursive=False):
            row = _finisher_row(anchor)
            if row is not None:
                rows.append(row)
    pages = [
        int(node["data-page"])
        for node in soup.select(".results-pagination [data-page]")
        if str(node.get("data-page", "")).isdigit()
    ]
    count_text = _text(soup.select_one(".results-top__heading-count"))
    count_match = re.search(r"\d+", count_text.replace(" ", ""))
    participants = int(count_match.group()) if count_match else None
    return FinisherPage(
        rows=rows,
        page_count=max(pages) if pages else 1,
        participants_count=participants,
    )


def parse_athlete_card(html: str, distance_km: float | None = None) -> AthleteCard:
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one(".results-race-detail") or soup
    country, gender, age = parse_country_line(
        _text(root.select_one(".results-race-detail__top-country"))
    )
    club = _club(_text(root.select_one(".results-race-detail__top-team")))
    bib = _bib(_text(root.select_one(".results-race-detail__top-start-number")))
    indicators = {
        _text(node.select_one(".results-indicator__label")): _text(
            node.select_one(".results-indicator__value")
        )
        for node in root.select(".results-indicator")
        if _text(node.select_one(".results-indicator__label"))
    }
    finish_time = parse_clock(indicators.get("Результат от личного старта", ""))
    gun_time = parse_clock(indicators.get("Результат от общего старта", ""))
    pace = parse_clock(indicators.get("Средний темп", ""))
    overall_place, overall_total = parse_place(indicators.get("По личному времени", ""))
    gun_place, gun_total = parse_place(indicators.get("По общему старту", ""))
    gender_place = gender_total = None
    age_group = None
    age_group_place = age_group_total = None
    for label, value in indicators.items():
        lowered = label.lower()
        if lowered.startswith("среди"):
            gender_place, gender_total = parse_place(value)
        elif "групп" in lowered and "место" not in lowered:
            age_group = label
            age_group_place, age_group_total = parse_place(value)
    raw_splits = _split_rows(root)
    if age_group_place is None:
        age_group_place = _group_place(raw_splits, distance_km)
    stored = [
        split
        for split in raw_splits
        if split.time_seconds is not None
    ]
    return AthleteCard(
        name=_text(root.select_one(".results-race-detail__top-racer-name")) or None,
        country=country,
        gender=gender,
        age=age,
        club=club,
        bib_number=bib,
        finish_time_seconds=finish_time,
        gun_time_seconds=gun_time,
        pace_seconds=pace,
        overall_place=overall_place,
        overall_total=overall_total,
        gender_place=gender_place,
        gender_total=gender_total,
        age_group=age_group,
        age_group_place=age_group_place,
        age_group_total=age_group_total,
        gun_place=gun_place,
        gun_total=gun_total,
        splits=stored,
    )


def _text(node) -> str:
    if node is None:
        return ""
    return clean(node.get_text(" ", strip=True))


def _header_meta(text: str) -> tuple[str | None, str | None, str | None, str | None]:
    parts = [part.strip() for part in clean(text).split(",") if part.strip()]
    start_date, end_date = parse_ru_date(parts[0]) if parts else (None, None)
    city = parts[1] if len(parts) > 1 else None
    subtitle = ", ".join(parts[2:]) if len(parts) > 2 else None
    return start_date, end_date, city, subtitle


def _subtitle_label(subtitle: str | None) -> str | None:
    if not subtitle:
        return None
    lowered = subtitle.lower()
    if lowered.startswith("соревнования"):
        rest = subtitle.split(None, 1)
        return rest[1].strip() if len(rest) > 1 else None
    return subtitle


def _distance_links(anchors) -> list[DistanceInfo]:
    distances: list[DistanceInfo] = []
    seen: set[int] = set()
    for anchor in anchors:
        match = _DISTANCE_ID_RE.search(anchor.get("href") or "")
        if match is None:
            continue
        distance_id = int(match.group(1))
        if distance_id in seen:
            continue
        seen.add(distance_id)
        label = _text(anchor) or str(distance_id)
        distance_km, discipline = parse_distance_label(label)
        distances.append(
            DistanceInfo(
                source_distance_id=distance_id,
                distance_label=label,
                distance_km=distance_km,
                discipline=discipline,
            )
        )
    return distances


def _finisher_row(anchor) -> FinisherRow | None:
    name = _text(anchor.select_one(".results-table__values-item-name"))
    href = anchor.get("href") or ""
    bib_match = _BIB_RE.search(href)
    bib = _text(anchor.select_one(".results-table__col-number"))
    if not bib and bib_match:
        bib = unquote(bib_match.group(1))
    if not name or not bib:
        return None
    country, gender, age = parse_country_line(
        _text(anchor.select_one(".results-table__values-item-country"))
    )
    place, _total = parse_place(_text(anchor.select_one(".results-table__values-item-place")))
    return FinisherRow(
        bib_number=bib,
        name=name,
        country=country,
        gender=gender,
        age=age,
        pace_seconds=parse_clock(_text(anchor.select_one(".results-table__col-pace"))),
        finish_time_seconds=parse_clock(_text(anchor.select_one(".results-table__col-result"))),
        overall_place=place,
    )


def _club(text: str) -> str | None:
    if not text:
        return None
    match = re.match(r"Команда:\s*(.*)", text, flags=re.IGNORECASE)
    value = match.group(1).strip() if match else text
    if value in _EMPTY:
        return None
    return value


def _bib(text: str) -> str | None:
    match = re.search(r"(\d+)\s*$", text)
    if match is None:
        return None
    return match.group(1)


def _split_rows(root) -> list[SplitRow]:
    block = root.select_one(".results-race-detail__body-time-points")
    if block is None:
        return []
    headings = [_text(item) for item in block.select(".results-table__headings-item")]
    index = {heading: position for position, heading in enumerate(headings)}
    rows: list[SplitRow] = []
    for row in block.select(".results-table__values"):
        cells = [_text(item) for item in row.select(".results-table__values-item")]
        if not cells or not cells[0]:
            continue

        def cell(heading: str) -> str:
            position = index.get(heading)
            if position is None or position >= len(cells):
                return ""
            return cells[position]

        overall, _ = parse_place(cell("Место общее"))
        gender_place, _ = parse_place(cell("Место по полу"))
        group_place, _ = parse_place(cell("Место в группе"))
        rows.append(
            SplitRow(
                checkpoint=cells[0],
                time_seconds=parse_clock(cell("Время на точке")),
                pace_seconds=parse_clock(cell("Средний темп")),
                overall_place=overall,
                gender_place=gender_place,
                age_group_place=group_place,
            )
        )
    return rows


def _group_place(splits: list[SplitRow], distance_km: float | None) -> int | None:
    if distance_km is None:
        return None
    for split in splits:
        checkpoint_km = _checkpoint_km(split.checkpoint)
        if checkpoint_km is None:
            continue
        if abs(checkpoint_km - distance_km) < 0.05:
            return split.age_group_place
    return None


def _checkpoint_km(label: str) -> float | None:
    match = _CHECKPOINT_KM_RE.search(label.replace("KM", "км").replace("km", "км"))
    if match is None:
        return None
    return float(match.group(1).replace(",", "."))
