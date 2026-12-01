"""Load RussiaRunning .xls protocols into the existing SQLite tables.

The spreadsheet has two finish columns. Through 2024 the official «Результат»
is gun time and «Индивидуальный результат» is net time. From 2025 «Результат»
is net time and «Абсолютный результат» is gun time. Net time goes to
finish_time_seconds, gun time to gun_time_seconds.

DNS is omitted: those runners did not start. Everyone who started is inserted,
including DNF and DSQ. Missing times and places are SQL NULL, which pandas
reads back as NaN. The schema is not changed.

    uv run runc-import data/kazan --city Казань
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

import xlrd

from dashboard.build import DEFAULT_CACHE, build_dashboard
from runc_scraper.db import (
    connect,
    mark_event_parsed,
    set_participants_count,
    upsert_event,
    utc_now,
)
from runc_scraper.parse import clean, parse_clock, parse_distance_label, parse_place, parse_ru_date

_TRANSLIT = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "e",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "y",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "h",
        "ц": "ts",
        "ч": "ch",
        "ш": "sh",
        "щ": "sch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "yu",
        "я": "ya",
    }
)

_NO_CLUB = {
    "нет",
    "нет клуба",
    "нет клуба/no club",
    "no club",
    "н/д",
    "н.д.",
    "отсутствует",
    "-",
    "—",
    "–",
}

_SKIP_STATUS = {"DNS"}
_COUNT_RE = re.compile(r"количество участников:\s*(\d+)", re.IGNORECASE)
_DISTANCE_SUFFIX_RE = re.compile(r"\s+(\d+(?:[.,]\d+)?\s*км)\s*$", re.IGNORECASE)
_FILENAME_KM_RE = re.compile(r"(\d+(?:[.,]\d+)?)km\b", re.IGNORECASE)
_MALE_RE = re.compile(r"м(?:\s|\d|$)")
_FEMALE_RE = re.compile(r"ж(?:\s|\d|$)")

_STOP_COLUMNS = {
    "финиш",
    "результат",
    "индивидуальный результат",
    "абсолютный результат",
    "статус",
    "комментарий",
}


@dataclass(frozen=True)
class SplitPoint:
    checkpoint: str
    checkpoint_order: int
    time_seconds: int
    pace_seconds: int | None


@dataclass(frozen=True)
class ProtocolFinisher:
    bib_number: str
    name: str
    gender: str | None
    age: int | None
    country: str | None
    club: str | None
    age_group: str | None
    finish_time_seconds: int | None
    gun_time_seconds: int | None
    overall_place: int | None
    gender_place: int | None
    age_group_place: int | None
    splits: tuple[SplitPoint, ...]


@dataclass(frozen=True)
class Protocol:
    race_title: str
    slug: str
    event_date: str | None
    end_date: str | None
    distance_label: str
    distance_km: float | None
    discipline: str
    source_distance_id: int
    participants_count: int | None
    finishers: tuple[ProtocolFinisher, ...]
    skipped: int
    source_name: str


def collect_protocol_paths(paths: list[Path]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            found.extend(
                item
                for item in sorted(path.rglob("*"))
                if item.is_file()
                and item.suffix.lower() == ".xls"
                and not item.name.startswith(".")
                and not item.name.startswith("~$")
            )
        elif path.is_file() and path.suffix.lower() == ".xls":
            found.append(path)
        elif path.exists():
            raise ValueError(f"{path}: нужен файл .xls или папка с такими файлами")
        else:
            raise ValueError(f"{path}: нет такого файла или папки")
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in found:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(path)
    return unique


def load_protocol(path: Path) -> Protocol:
    return parse_protocol(_read_rows(path), source_name=path.name)


def parse_protocol(rows: list[list[object]], *, source_name: str) -> Protocol:
    header_index, header = _find_header(rows, source_name)
    original_title, event_date, end_date, participants = _preamble(rows[:header_index])
    race_title, distance_label = _split_race_title(original_title)
    distance_km, discipline = _distance(distance_label, original_title)
    if distance_label is None or distance_km is None:
        file_km, file_label = _distance_from_filename(source_name)
        if distance_label is None:
            distance_label = file_label
        if distance_km is None:
            distance_km = file_km
    if not race_title:
        race_title = Path(source_name).stem
    if not distance_label:
        distance_label = "дистанция"
        discipline = discipline or "run"
    if discipline is None:
        discipline = "run"
    columns = {label.casefold(): index for index, label in enumerate(header) if label}
    finishers, skipped = _finishers(rows[header_index + 1 :], columns, header)
    return Protocol(
        race_title=race_title,
        slug=slugify(race_title),
        event_date=event_date,
        end_date=end_date,
        distance_label=distance_label,
        distance_km=distance_km,
        discipline=discipline,
        source_distance_id=_source_distance_id(distance_km, distance_label),
        participants_count=participants,
        finishers=tuple(finishers),
        skipped=skipped,
        source_name=source_name,
    )


def slugify(title: str) -> str:
    lowered = title.casefold().replace("ё", "е").translate(_TRANSLIT)
    slug = re.sub(r"[^a-z0-9]+", "_", lowered).strip("_")
    return slug or "race"


def import_paths(
    conn: sqlite3.Connection,
    paths: list[Path],
    *,
    city: str | None = None,
) -> list[Protocol]:
    files = collect_protocol_paths(paths)
    if not files:
        raise ValueError("не найдено ни одного файла .xls")
    stored: list[Protocol] = []
    titles_by_slug: dict[str, str] = {}
    for path in files:
        print(f"{path}: читаю", flush=True)
        protocol = load_protocol(path)
        slug = protocol.slug
        previous = titles_by_slug.get(slug)
        if previous is not None and previous != protocol.race_title:
            suffix = protocol.event_date or "2"
            slug = f"{slug}_{suffix}"
            protocol = replace(protocol, slug=slug)
        titles_by_slug[slug] = protocol.race_title
        store_protocol(conn, protocol, city=city, source_url=_source_url(path))
        conn.commit()
        stored.append(protocol)
        print(
            f"{protocol.race_title} / {protocol.distance_label}: "
            f"{len(protocol.finishers)} финишёров, пропущено {protocol.skipped}",
            flush=True,
        )
    races = len({item.slug for item in stored})
    finishers = sum(len(item.finishers) for item in stored)
    print(f"Готово: {races} стартов, {len(stored)} дистанций, {finishers} финишёров")
    return stored


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Загрузить протоколы .xls в базу, не меняя схему"
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="Файл .xls или папка с протоколами, например data/kazan",
    )
    parser.add_argument("--db", default="data/runc.sqlite", help="Путь к файлу SQLite")
    parser.add_argument("--city", help="Город старта, например Казань")
    args = parser.parse_args()
    city = clean(args.city) or None
    conn = connect(Path(args.db))
    conn.execute("PRAGMA busy_timeout = 60000")
    try:
        import_paths(conn, [Path(path) for path in args.paths], city=city)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
    finally:
        conn.close()
    build_dashboard(Path(args.db), DEFAULT_CACHE)


def _read_rows(path: Path) -> list[list[object]]:
    try:
        book = xlrd.open_workbook(path)
    except xlrd.XLRDError as exc:
        raise ValueError(f"{path}: не удалось прочитать .xls ({exc})") from exc
    fallback: list[list[object]] | None = None
    for index in range(book.nsheets):
        sheet = book.sheet_by_index(index)
        rows = [
            [sheet.cell_value(row, column) for column in range(sheet.ncols)]
            for row in range(sheet.nrows)
        ]
        if fallback is None and rows:
            fallback = rows
        if _find_header(rows, path.name, required=False) is not None:
            return rows
    if fallback is None:
        raise ValueError(f"{path}: пустой файл")
    return fallback


def _find_header(
    rows: list[list[object]],
    source_name: str,
    *,
    required: bool = True,
) -> tuple[int, list[str]] | None:
    for index, row in enumerate(rows[:40]):
        labels = [_cell_text(cell) for cell in row]
        folded = {label.casefold() for label in labels if label}
        if "место" in folded and "номер" in folded:
            return index, labels
    if not required:
        return None
    raise ValueError(f"{source_name}: нет строки заголовка с колонками «Место» и «Номер»")


def _preamble(
    rows: list[list[object]],
) -> tuple[str, str | None, str | None, int | None]:
    title = ""
    event_date: str | None = None
    end_date: str | None = None
    participants: int | None = None
    for row in rows:
        for cell in row:
            text = _cell_text(cell)
            if not text:
                continue
            if participants is None:
                count = _COUNT_RE.search(text)
                if count is not None:
                    participants = int(count.group(1))
                    continue
            if event_date is None:
                start, end = parse_ru_date(text)
                if start is not None:
                    event_date, end_date = start, end
                    continue
            if not title:
                title = text
    return title, event_date, end_date, participants


def _split_race_title(title: str) -> tuple[str, str | None]:
    match = _DISTANCE_SUFFIX_RE.search(title)
    if match is None:
        return title, None
    label = clean(match.group(1))
    race = title[: match.start()].strip()
    return race or title, label


def _distance(label: str | None, original_title: str) -> tuple[float | None, str]:
    _, discipline = parse_distance_label(original_title or label or "")
    if not label:
        return None, discipline
    distance_km, label_discipline = parse_distance_label(label)
    if discipline == "run":
        discipline = label_discipline
    return distance_km, discipline


def _distance_from_filename(source_name: str) -> tuple[float | None, str | None]:
    stem = Path(source_name).stem.casefold().replace("ё", "е")
    if "half" in stem or "полумарафон" in stem:
        return 21.1, "21,1 км"
    match = _FILENAME_KM_RE.search(stem)
    if match is not None:
        kilometers = float(match.group(1).replace(",", "."))
        return kilometers, _label_from_km(kilometers)
    if "marathon" in stem or "марафон" in stem:
        return 42.2, "42,2 км"
    return None, None


def _label_from_km(kilometers: float) -> str:
    if abs(kilometers - round(kilometers)) < 1e-9:
        return f"{int(round(kilometers))} км"
    rendered = f"{kilometers:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{rendered} км"


def _source_distance_id(distance_km: float | None, label: str) -> int:
    if distance_km is not None and distance_km > 0:
        return int(round(distance_km * 100))
    return (sum(label.encode("utf-8")) % 1_000_000_000) or 1


def _finishers(
    rows: list[list[object]],
    columns: dict[str, int],
    header: list[str],
) -> tuple[list[ProtocolFinisher], int]:
    def take(row: list[object], *names: str) -> object:
        for name in names:
            index = columns.get(name)
            if index is not None and index < len(row):
                return row[index]
        return ""

    split_columns = _split_columns(header, columns)
    finishers: list[ProtocolFinisher] = []
    skipped = 0
    seen_bibs: dict[str, int] = {}
    for row in rows:
        if not row or all(cell == "" or cell is None for cell in row):
            continue
        status = _cell_text(take(row, "статус")).upper()
        if status in _SKIP_STATUS:
            skipped += 1
            continue
        finish_time, gun_time = _finish_and_gun(
            take(row, "результат"),
            take(row, "финиш"),
            take(row, "индивидуальный результат"),
            take(row, "абсолютный результат"),
        )
        name = clean(
            f"{_cell_text(take(row, 'фамилия'))} {_cell_text(take(row, 'имя', 'фио', 'участник'))}"
        )
        if not name:
            name = _cell_text(take(row, "фио", "участник"))
        if not name:
            skipped += 1
            continue
        bib = _bib(take(row, "номер"))
        if not bib:
            skipped += 1
            continue
        seen_bibs[bib] = seen_bibs.get(bib, 0) + 1
        if seen_bibs[bib] > 1:
            bib = f"{bib}~{seen_bibs[bib]}"
        category = _cell_text(take(row, "категория")) or None
        finishers.append(
            ProtocolFinisher(
                bib_number=bib,
                name=name,
                gender=_gender(_cell_text(take(row, "пол")), category or ""),
                age=_age(take(row, "возраст")),
                country=_cell_text(take(row, "страна")) or None,
                club=_club(take(row, "клуб")),
                age_group=category,
                finish_time_seconds=finish_time,
                gun_time_seconds=gun_time,
                overall_place=_place(take(row, "место")),
                gender_place=_place(take(row, "место м/ж")),
                age_group_place=_place(take(row, "место в категории")),
                splits=tuple(_splits(row, split_columns)),
            )
        )
    return finishers, skipped


def _split_columns(header: list[str], columns: dict[str, int]) -> list[tuple[int, str]]:
    start = columns.get("старт")
    if start is None:
        return []
    points: list[tuple[int, str]] = []
    for index in range(start + 1, len(header)):
        label = header[index]
        if not label:
            continue
        if label.casefold() in _STOP_COLUMNS:
            break
        points.append((index, label))
    return points


def _splits(row: list[object], columns: list[tuple[int, str]]) -> list[SplitPoint]:
    points: list[SplitPoint] = []
    seen: dict[str, int] = {}
    for index, label in columns:
        if index >= len(row):
            continue
        seconds = _seconds(row[index])
        if seconds is None:
            continue
        checkpoint = clean(label) or f"КП {index}"
        seen[checkpoint] = seen.get(checkpoint, 0) + 1
        if seen[checkpoint] > 1:
            checkpoint = f"{checkpoint} ({seen[checkpoint]})"
        checkpoint_km, _discipline = parse_distance_label(label)
        pace = _pace(seconds, checkpoint_km)
        points.append(
            SplitPoint(
                checkpoint=checkpoint,
                checkpoint_order=len(points) + 1,
                time_seconds=seconds,
                pace_seconds=pace,
            )
        )
    return points


def _finish_and_gun(
    official: object,
    finish_split: object,
    individual: object,
    absolute: object,
) -> tuple[int | None, int | None]:
    """Return net time and gun time.

    «Индивидуальный результат» is net. «Абсолютный результат» is gun.
    «Результат» (or the finish split, if the result cell is empty) is the
    other of the two: gun in the older files, net in the newer ones.
    """
    official_seconds = _seconds(official)
    if official_seconds is None:
        official_seconds = _seconds(finish_split)
    net = _seconds(individual)
    gun = _seconds(absolute)
    if net is not None:
        finish = net
        gun_time = official_seconds if official_seconds is not None else gun
    elif gun is not None:
        finish = official_seconds if official_seconds is not None else gun
        gun_time = gun
    else:
        finish = official_seconds
        gun_time = None
    if finish is not None and gun_time is not None and gun_time < finish:
        finish, gun_time = gun_time, finish
    return finish, gun_time


def _gender(sex: str, category: str) -> str | None:
    return _gender_text(sex) or _gender_text(category)


def _gender_text(value: str) -> str | None:
    text = clean(value).casefold().replace("ё", "е")
    if not text:
        return None
    if text in {"m", "f"}:
        return text.upper()
    if "женщин" in text or text.startswith("жен") or _FEMALE_RE.match(text):
        return "F"
    if "мужчин" in text or text.startswith("муж") or _MALE_RE.match(text):
        return "M"
    return None


def _club(value: object) -> str | None:
    text = _cell_text(value)
    if not text or not re.search(r"\w", text, re.UNICODE):
        return None
    key = re.sub(r"\s*/\s*", "/", text.casefold())
    if key in _NO_CLUB:
        return None
    return text


def _bib(value: object) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    return clean(str(value))


def _age(value: object) -> int | None:
    number = _whole(value)
    if number is None or not 0 < number < 120:
        return None
    return number


def _place(value: object) -> int | None:
    number = _whole(value)
    if number is not None:
        return number if number > 0 else None
    if value is None:
        return None
    place, _total = parse_place(str(value))
    return place


def _whole(value: object) -> int | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            return None
        return int(value)
    text = clean(str(value))
    if text.isdigit():
        return int(text)
    return None


def _seconds(value: object) -> int | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        if not 0 < float(value) < 1:
            return None
        return int(round(float(value) * 86400))
    return parse_clock(str(value))


def _pace(seconds: int | None, kilometers: float | None) -> int | None:
    if seconds is None or kilometers is None or kilometers <= 0 or seconds <= 0:
        return None
    return int(round(seconds / kilometers))


def _cell_text(value: object) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, float):
        return clean(str(value))
    if isinstance(value, int):
        return str(value)
    return clean(str(value))


def _source_url(path: Path) -> str:
    folder = path.parent
    try:
        return folder.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return folder.resolve().as_posix()


def store_protocol(
    conn: sqlite3.Connection,
    protocol: Protocol,
    *,
    city: str | None,
    source_url: str,
) -> None:
    race_id = _upsert_race(conn, protocol, city=city, source_url=source_url)
    existing = conn.execute(
        """
        SELECT city FROM events
        WHERE race_id = ? AND source_distance_id = ?
        """,
        (race_id, protocol.source_distance_id),
    ).fetchone()
    event_city = city
    if event_city is None and existing is not None:
        event_city = existing["city"]
    event_id = upsert_event(
        conn,
        race_id=race_id,
        source_distance_id=protocol.source_distance_id,
        title=protocol.race_title,
        event_date=protocol.event_date,
        city=event_city,
        distance_km=protocol.distance_km,
        distance_label=protocol.distance_label,
        discipline=protocol.discipline,
    )
    set_participants_count(conn, event_id, protocol.participants_count)
    _replace_results(conn, event_id, protocol)
    mark_event_parsed(conn, event_id)


def _upsert_race(
    conn: sqlite3.Connection,
    protocol: Protocol,
    *,
    city: str | None,
    source_url: str,
) -> int:
    row = conn.execute(
        """
        INSERT INTO races (slug, title, city, start_date, end_date, source_url, discovered_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            title = excluded.title,
            city = COALESCE(excluded.city, races.city),
            start_date = COALESCE(excluded.start_date, races.start_date),
            end_date = COALESCE(excluded.end_date, races.end_date),
            source_url = excluded.source_url
        RETURNING id
        """,
        (
            protocol.slug,
            protocol.race_title,
            city,
            protocol.event_date,
            protocol.end_date,
            source_url,
            utc_now(),
        ),
    ).fetchone()
    return int(row["id"])


def _replace_results(conn: sqlite3.Connection, event_id: int, protocol: Protocol) -> None:
    fetched_at = utc_now()
    classified = [row for row in protocol.finishers if row.overall_place is not None]
    overall_total = len(classified) or None
    gender_totals = Counter(
        row.gender for row in classified if row.gender and row.gender_place is not None
    )
    age_totals = Counter(
        row.age_group
        for row in classified
        if row.age_group and row.age_group_place is not None
    )
    conn.execute("DROP TABLE IF EXISTS _import_bibs")
    conn.execute("CREATE TEMP TABLE _import_bibs (bib_number TEXT PRIMARY KEY)")
    conn.executemany(
        "INSERT INTO _import_bibs (bib_number) VALUES (?)",
        [(row.bib_number,) for row in protocol.finishers],
    )
    conn.executemany(
        """
        INSERT INTO results (
            event_id, name, gender, age, bib_number, club, age_group,
            finish_time_seconds, gun_time_seconds, pace_seconds,
            overall_place, overall_total, gender_place, gender_total,
            age_group_place, age_group_total, country, details_fetched_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id, bib_number) DO UPDATE SET
            name = excluded.name,
            gender = excluded.gender,
            age = excluded.age,
            club = excluded.club,
            age_group = excluded.age_group,
            finish_time_seconds = excluded.finish_time_seconds,
            gun_time_seconds = excluded.gun_time_seconds,
            pace_seconds = excluded.pace_seconds,
            overall_place = excluded.overall_place,
            overall_total = excluded.overall_total,
            gender_place = excluded.gender_place,
            gender_total = excluded.gender_total,
            age_group_place = excluded.age_group_place,
            age_group_total = excluded.age_group_total,
            country = excluded.country,
            details_fetched_at = excluded.details_fetched_at
        """,
        [
            (
                event_id,
                row.name,
                row.gender,
                row.age,
                row.bib_number,
                row.club,
                row.age_group,
                row.finish_time_seconds,
                row.gun_time_seconds,
                _pace(row.finish_time_seconds, protocol.distance_km),
                row.overall_place,
                overall_total,
                row.gender_place,
                gender_totals.get(row.gender) if row.gender else None,
                row.age_group_place,
                age_totals.get(row.age_group) if row.age_group else None,
                row.country,
                fetched_at,
            )
            for row in protocol.finishers
        ],
    )
    conn.execute(
        """
        DELETE FROM splits
        WHERE result_id IN (SELECT id FROM results WHERE event_id = ?)
        """,
        (event_id,),
    )
    conn.execute(
        """
        DELETE FROM results
        WHERE event_id = ?
          AND bib_number NOT IN (SELECT bib_number FROM _import_bibs)
        """,
        (event_id,),
    )
    ids = {
        row["bib_number"]: int(row["id"])
        for row in conn.execute(
            "SELECT id, bib_number FROM results WHERE event_id = ?",
            (event_id,),
        )
    }
    split_rows = []
    for finisher in protocol.finishers:
        result_id = ids[finisher.bib_number]
        for split in finisher.splits:
            split_rows.append(
                (
                    result_id,
                    split.checkpoint,
                    split.checkpoint_order,
                    split.time_seconds,
                    split.pace_seconds,
                )
            )
    conn.executemany(
        """
        INSERT INTO splits (
            result_id, checkpoint, checkpoint_order, time_seconds, pace_seconds
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        split_rows,
    )
    conn.execute("DROP TABLE IF EXISTS _import_bibs")


if __name__ == "__main__":
    main()
