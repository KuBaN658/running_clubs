from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3

from dashboard.precompute import precompute
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import median

from dashboard.normalize import (
    START_YEAR,
    ClubNormalizer,
    age_band,
    base_category,
    birth_date_interval,
    classify_kind,
    clean_text,
    competition_key,
    distance_group,
    distance_key,
    estimated_birth_year,
    fold,
    intersect_birth_date_intervals,
    parse_distance,
    stage_of,
    stable_id,
    team_name,
)

BUILD_VERSION = 9
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = ROOT / "data" / "runc.sqlite"
DEFAULT_CACHE = ROOT / "dashboard" / ".cache" / "dashboard.sqlite"

SCHEMA = """
CREATE TABLE starts (
    result_id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL,
    race_id INTEGER NOT NULL,
    race_slug TEXT NOT NULL,
    race_title TEXT NOT NULL,
    event_label TEXT NOT NULL,
    event_date TEXT NOT NULL,
    year INTEGER NOT NULL,
    city TEXT,
    distance_km REAL,
    distance_key TEXT NOT NULL,
    distance_group TEXT NOT NULL,
    kind TEXT NOT NULL,
    stage TEXT NOT NULL,
    competition_key TEXT NOT NULL,
    club_id TEXT,
    athlete_id TEXT,
    name TEXT NOT NULL,
    name_search TEXT NOT NULL,
    gender TEXT,
    age INTEGER,
    age_band TEXT NOT NULL,
    finish_time_seconds INTEGER,
    pace_seconds INTEGER,
    overall_place INTEGER,
    overall_total INTEGER,
    gender_place INTEGER,
    gender_total INTEGER,
    age_group TEXT,
    age_group_place INTEGER,
    age_group_total INTEGER,
    participant_id TEXT,
    is_primary INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE corrections (
    event_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    reason TEXT NOT NULL
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def _readonly(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 60000")
    return connection


def source_fingerprint(source: Path) -> str:
    parts = [str(source.resolve())]
    with _readonly(source) as connection:
        row = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM results) AS results,
                (SELECT COALESCE(MAX(id), 0) FROM results) AS max_result,
                (SELECT COALESCE(MAX(parsed_at), '') FROM events) AS last_parsed
            """
        ).fetchone()
        parts.extend(str(row[key]) for key in row.keys())
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def needs_build(source: Path, cache: Path) -> bool:
    if not cache.exists():
        return True
    try:
        with _readonly(cache) as connection:
            meta = dict(connection.execute("SELECT key, value FROM meta"))
        return (
            meta.get("build_version") != str(BUILD_VERSION)
            or meta.get("source_fingerprint") != source_fingerprint(source)
        )
    except sqlite3.DatabaseError:
        return True


def build_dashboard(
    source: Path = DEFAULT_SOURCE,
    cache: Path = DEFAULT_CACHE,
    *,
    force: bool = False,
) -> bool:
    source = source.resolve()
    cache = cache.resolve()
    if not source.exists():
        raise FileNotFoundError(f"Не найдена база результатов: {source}")
    if not force and not needs_build(source, cache):
        return False
    cache.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix="dashboard-build-", suffix=".sqlite", dir=cache.parent
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    fingerprint = source_fingerprint(source)
    started = datetime.now(timezone.utc)
    try:
        _build(source, temporary, fingerprint, started)
        os.replace(temporary, cache)
    finally:
        temporary.unlink(missing_ok=True)
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    print(f"Аналитическая витрина обновлена за {elapsed:.1f} с: {cache}", flush=True)
    return True


def _build(source: Path, temporary: Path, fingerprint: str, started: datetime) -> None:
    normalizer = ClubNormalizer(Path(__file__).with_name("club_aliases.json"))
    destination = sqlite3.connect(temporary)
    destination.row_factory = sqlite3.Row
    destination.executescript(SCHEMA)
    destination.execute("PRAGMA journal_mode = OFF")
    destination.execute("PRAGMA synchronous = OFF")
    destination.execute("PRAGMA temp_store = MEMORY")
    query = """
        WITH event_stats AS (
            SELECT
                event_id,
                COUNT(*) AS total,
                SUM(age IS NOT NULL) AS with_age,
                SUM(gender IS NOT NULL) AS with_gender
            FROM results
            GROUP BY event_id
        )
        SELECT
            r.*,
            e.race_id,
            e.title AS event_title,
            e.event_date,
            e.city AS event_city,
            e.distance_label,
            e.distance_km AS stored_distance,
            e.discipline,
            e.participants_count,
            c.slug AS race_slug,
            c.title AS race_title,
            c.city AS race_city,
            s.total AS event_total,
            s.with_age,
            s.with_gender
        FROM results r
        JOIN events e ON e.id = r.event_id
        JOIN races c ON c.id = e.race_id
        JOIN event_stats s ON s.event_id = e.id
        WHERE e.event_date >= ?
        ORDER BY r.id
    """
    insert_sql = """
        INSERT INTO starts (
            result_id, event_id, race_id, race_slug, race_title, event_label,
            event_date, year, city, distance_km, distance_key, distance_group,
            kind, stage, competition_key, club_id, name, name_search, gender,
            age, age_band, finish_time_seconds, pace_seconds, overall_place,
            overall_total, gender_place, gender_total, age_group,
            age_group_place, age_group_total
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    corrected_events: dict[int, tuple[str, str]] = {}
    inserted = 0
    with _readonly(source) as origin:
        excluded = origin.execute(
            "SELECT COUNT(*) FROM results r JOIN events e ON e.id = r.event_id WHERE e.event_date < ?",
            (f"{START_YEAR}-01-01",),
        ).fetchone()[0]
        cursor = origin.execute(query, (f"{START_YEAR}-01-01",))
        batch = []
        for row in cursor:
            kind = classify_kind(
                row["discipline"], row["event_total"], row["with_age"], row["with_gender"]
            )
            if row["discipline"] == "relay" and kind == "run":
                corrected_events[row["event_id"]] = (
                    row["event_title"],
                    "В протоколе указаны личные результаты с возрастом и полом; строки учтены как личные старты, а не команды.",
                )
            kilometers = parse_distance(row["distance_label"], row["stored_distance"])
            dkey = distance_key(kilometers)
            stage = stage_of(row["distance_label"])
            category = base_category(row["distance_label"])
            logical_key = competition_key(row["race_id"], kind, dkey, category)
            club_value = row["club"]
            if kind == "relay" and not club_value:
                club_value = team_name(row["name"])
            club_id, _ = normalizer.normalize(club_value)
            name = clean_text(row["name"])
            age = row["age"] if row["age"] is not None and 0 < row["age"] < 120 else None
            finish = row["finish_time_seconds"]
            pace = row["pace_seconds"]
            if pace is None and finish and kilometers:
                pace = round(finish / kilometers)
            year = int(row["event_date"][:4])
            batch.append(
                (
                    row["id"], row["event_id"], row["race_id"], row["race_slug"],
                    row["race_title"], row["distance_label"], row["event_date"], year,
                    row["event_city"] or row["race_city"], kilometers, dkey,
                    distance_group(kilometers, row["race_title"]), kind, stage, logical_key, club_id,
                    name, fold(name), row["gender"], age, age_band(age), finish, pace,
                    row["overall_place"],
                    row["overall_total"] or row["participants_count"],
                    row["gender_place"], row["gender_total"], row["age_group"],
                    row["age_group_place"], row["age_group_total"],
                )
            )
            if len(batch) >= 5000:
                destination.executemany(insert_sql, batch)
                inserted += len(batch)
                batch.clear()
        if batch:
            destination.executemany(insert_sql, batch)
            inserted += len(batch)
    print(f"Прочитано результатов с {START_YEAR} года: {inserted}", flush=True)
    destination.executemany(
        "INSERT INTO corrections (event_id, title, reason) VALUES (?, ?, ?)",
        [(event_id, title, reason) for event_id, (title, reason) in corrected_events.items()],
    )
    destination.execute(
        "CREATE TABLE clubs (id TEXT PRIMARY KEY, name TEXT NOT NULL, name_search TEXT NOT NULL)"
    )
    destination.executemany(
        "INSERT INTO clubs (id, name, name_search) VALUES (?, ?, ?)", normalizer.rows()
    )
    _assign_athletes(destination)
    print("Спортсмены различены по имени, полу, дате рождения, клубу и темпу", flush=True)
    destination.execute(
        "UPDATE starts SET participant_id = COALESCE(athlete_id, 'team:' || COALESCE(club_id, '') || ':' || name_search)"
    )
    destination.execute("CREATE INDEX ix_primary_order ON starts(competition_key, participant_id, result_id)")
    destination.executescript(
        """
        CREATE TABLE primary_results AS
        SELECT ranked.result_id AS result_id FROM (
            SELECT starts.result_id AS result_id, ROW_NUMBER() OVER (
                PARTITION BY competition_key, participant_id
                ORDER BY
                    CASE stage WHEN 'final' THEN 0 WHEN 'semifinal' THEN 1
                         WHEN 'quarterfinal' THEN 2 WHEN 'single' THEN 3 ELSE 4 END,
                    overall_place IS NULL, overall_place,
                    finish_time_seconds IS NULL, finish_time_seconds,
                    result_id
            ) AS position
            FROM starts
        ) AS ranked WHERE ranked.position = 1;
        UPDATE starts SET is_primary = 0;
        UPDATE starts SET is_primary = 1
        WHERE result_id IN (SELECT result_id FROM primary_results);
        DROP TABLE primary_results;
        """
    )
    print("Основные результаты выбраны; строим индексы и годовые срезы", flush=True)
    _aggregate(destination)
    precompute(destination)
    destination.execute("ANALYZE")
    print("Агрегаты, индексы и статистики графиков готовы", flush=True)
    years = destination.execute("SELECT MIN(year), MAX(year) FROM starts").fetchone()
    cities = [
        row[0]
        for row in destination.execute(
            "SELECT DISTINCT city FROM starts WHERE city IS NOT NULL ORDER BY city"
        )
    ]
    metadata = {
        "build_version": str(BUILD_VERSION),
        "source_fingerprint": fingerprint,
        "source_path": str(source),
        "generated_at": started.replace(microsecond=0).isoformat(),
        "last_event_date": destination.execute("SELECT MAX(event_date) FROM starts").fetchone()[0] or "",
        "start_year": str(START_YEAR),
        "raw_rows": str(inserted),
        "excluded_before_start": str(excluded),
        "primary_rows": str(destination.execute("SELECT COUNT(*) FROM starts WHERE is_primary = 1").fetchone()[0]),
        "multi_round_rows": str(destination.execute("SELECT COUNT(*) FROM starts WHERE is_primary = 0").fetchone()[0]),
        "corrected_relay_events": str(len(corrected_events)),
        "min_year": str(years[0]) if years[0] is not None else "",
        "max_year": str(years[1]) if years[1] is not None else "",
        "cities_json": json.dumps(cities, ensure_ascii=False),
        "club_count": str(destination.execute("SELECT COUNT(*) FROM clubs").fetchone()[0]),
        "athlete_count": str(destination.execute("SELECT COUNT(*) FROM athletes").fetchone()[0]),
        "rows_with_club": str(destination.execute("SELECT COUNT(*) FROM starts WHERE is_primary = 1 AND club_id IS NOT NULL").fetchone()[0]),
    }
    destination.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", metadata.items())
    destination.commit()
    destination.close()


@dataclass(slots=True)
class _AthleteProfile:
    anchor_id: int
    birth_interval: tuple[date, date] | None = None
    club_ids: set[str] = field(default_factory=set)
    event_ids: set[int] = field(default_factory=set)
    paces: dict[str, list[int]] = field(default_factory=dict)

    def accepts(self, event_id: int, interval: tuple[date, date] | None) -> bool:
        if event_id in self.event_ids:
            return False
        return (
            interval is None
            or self.birth_interval is None
            or intersect_birth_date_intervals(self.birth_interval, interval) is not None
        )

    def add(
        self,
        *,
        event_id: int,
        club_id: str | None,
        distance_key: str,
        pace_seconds: int | None,
        interval: tuple[date, date] | None,
    ) -> None:
        if interval is not None:
            self.birth_interval = intersect_birth_date_intervals(self.birth_interval, interval)
        if club_id is not None:
            self.club_ids.add(club_id)
        self.event_ids.add(event_id)
        if distance_key != "unknown" and pace_seconds is not None and 60 <= pace_seconds <= 1800:
            history = self.paces.setdefault(distance_key, [])
            history.append(pace_seconds)
            del history[:-5]


def _choose_profile(
    candidates: list[_AthleteProfile],
    *,
    club_id: str | None,
    distance_key: str,
    pace_seconds: int | None,
) -> _AthleteProfile:
    if club_id is not None:
        same_club = [profile for profile in candidates if club_id in profile.club_ids]
        if same_club:
            candidates = same_club
    if (
        len(candidates) > 1
        and distance_key != "unknown"
        and pace_seconds is not None
        and 60 <= pace_seconds <= 1800
        and all(profile.paces.get(distance_key) for profile in candidates)
    ):
        differences = [
            abs(pace_seconds - median(profile.paces[distance_key]))
            for profile in candidates
        ]
        best = min(differences)
        if differences.count(best) == 1:
            return candidates[differences.index(best)]
    return min(candidates, key=lambda profile: profile.anchor_id)


def _assign_athletes(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE athletes (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            name_search TEXT NOT NULL,
            gender TEXT,
            birth_year INTEGER
        )
        """
    )
    cursor = connection.execute(
        """
        SELECT result_id, event_id, event_date, name, name_search, gender, age,
               club_id, distance_key, pace_seconds
        FROM starts WHERE kind != 'relay'
        ORDER BY name_search, gender, event_date, result_id
        """
    )
    current_key = None
    profiles: list[_AthleteProfile] = []
    display_name = ""
    updates = []
    athlete_rows = []

    def flush() -> None:
        nonlocal profiles
        if not profiles:
            return
        name_search, gender = current_key
        for profile in profiles:
            identity = f"{name_search}|{gender or 'unknown'}|{profile.anchor_id}"
            athlete_id = stable_id("athlete", identity)
            birth_year = estimated_birth_year(profile.birth_interval)
            athlete_rows.append((athlete_id, display_name, name_search, gender, birth_year))
        profiles = []

    def flush_updates() -> None:
        if updates:
            connection.executemany("UPDATE starts SET athlete_id = ? WHERE result_id = ?", updates)
            updates.clear()

    for row in cursor:
        key = (row["name_search"], row["gender"])
        if key != current_key:
            flush()
            flush_updates()
            current_key = key
            display_name = row["name"]
        interval = birth_date_interval(row["event_date"], row["age"])
        candidates = [
            profile for profile in profiles if profile.accepts(row["event_id"], interval)
        ]
        if candidates:
            profile = _choose_profile(
                candidates,
                club_id=row["club_id"],
                distance_key=row["distance_key"],
                pace_seconds=row["pace_seconds"],
            ) if len(candidates) > 1 else candidates[0]
        else:
            profile = _AthleteProfile(anchor_id=row["result_id"])
            profiles.append(profile)
        profile.add(
            event_id=row["event_id"],
            club_id=row["club_id"],
            distance_key=row["distance_key"],
            pace_seconds=row["pace_seconds"],
            interval=interval,
        )
        identity = f"{row['name_search']}|{row['gender'] or 'unknown'}|{profile.anchor_id}"
        updates.append((stable_id("athlete", identity), row["result_id"]))
        if len(updates) >= 10000:
            flush_updates()
    flush()
    flush_updates()
    connection.executemany(
        "INSERT INTO athletes (id, name, name_search, gender, birth_year) VALUES (?, ?, ?, ?, ?)",
        athlete_rows,
    )


def _aggregate(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE athlete_years AS
        SELECT athlete_id, year, COUNT(*) AS starts,
               SUM(finish_time_seconds IS NOT NULL) AS finishes
        FROM starts
        WHERE is_primary = 1 AND athlete_id IS NOT NULL
        GROUP BY athlete_id, year;

        CREATE TABLE club_athlete_years AS
        SELECT club_id, athlete_id, year, COUNT(*) AS starts,
               SUM(finish_time_seconds IS NOT NULL) AS finishes
        FROM starts
        WHERE is_primary = 1 AND athlete_id IS NOT NULL AND club_id IS NOT NULL
        GROUP BY club_id, athlete_id, year;

        CREATE TABLE club_athletes AS
        SELECT club_id, athlete_id, MIN(year) AS first_year, MAX(year) AS last_year,
               SUM(starts) AS starts
        FROM club_athlete_years
        GROUP BY club_id, athlete_id;

        CREATE TABLE athlete_stats AS
        WITH stats AS (
            SELECT athlete_id, MIN(year) AS first_year, MAX(year) AS last_year,
                   COUNT(*) AS starts, SUM(finish_time_seconds IS NOT NULL) AS finishes,
                   SUM(overall_place <= 3) AS podiums
            FROM starts
            WHERE is_primary = 1 AND athlete_id IS NOT NULL
            GROUP BY athlete_id
        ), ranked_clubs AS (
            SELECT athlete_id, club_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY athlete_id ORDER BY COUNT(*) DESC, MAX(event_date) DESC, club_id
                   ) AS position
            FROM starts
            WHERE is_primary = 1 AND athlete_id IS NOT NULL AND club_id IS NOT NULL
            GROUP BY athlete_id, club_id
        )
        SELECT stats.*, ranked_clubs.club_id AS main_club_id
        FROM stats
        LEFT JOIN ranked_clubs ON ranked_clubs.athlete_id = stats.athlete_id AND ranked_clubs.position = 1;

        CREATE TABLE club_stats AS
        SELECT club_id, MIN(year) AS first_year, MAX(year) AS last_year,
               COUNT(*) AS starts, COUNT(DISTINCT athlete_id) AS athletes,
               COUNT(DISTINCT race_id) AS races
        FROM starts
        WHERE is_primary = 1 AND club_id IS NOT NULL
        GROUP BY club_id;

        CREATE INDEX ix_starts_year ON starts(is_primary, year);
        CREATE INDEX ix_starts_club ON starts(is_primary, club_id, year);
        CREATE INDEX ix_starts_athlete ON starts(is_primary, athlete_id, event_date);
        CREATE INDEX ix_starts_distance ON starts(is_primary, distance_key, year);
        CREATE INDEX ix_starts_race ON starts(is_primary, race_id, club_id);
        CREATE INDEX ix_athletes_search ON athletes(name_search);
        CREATE INDEX ix_athlete_years ON athlete_years(athlete_id, year);
        CREATE INDEX ix_club_athlete_years ON club_athlete_years(club_id, year, athlete_id);
        CREATE INDEX ix_club_athletes ON club_athletes(club_id, first_year);
        CREATE INDEX ix_club_athletes_pair ON club_athletes(club_id, athlete_id);
        CREATE INDEX ix_athlete_stats_starts ON athlete_stats(starts);
        CREATE INDEX ix_club_stats_starts ON club_stats(starts);
        """
    )
    prepare_athlete_search(connection)


def prepare_athlete_search(connection: sqlite3.Connection) -> None:
    """Install search indexes on both newly built and published snapshots."""
    with connection:
        connection.execute("BEGIN")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS ix_athlete_stats_athlete ON athlete_stats(athlete_id)"
        )
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'athlete_search'"
        ).fetchone() is None:
            connection.execute(
                """
                CREATE VIRTUAL TABLE athlete_search USING fts5(
                    name_search, content = 'athletes', content_rowid = 'rowid',
                    tokenize = 'trigram'
                )
                """
            )
            connection.execute("INSERT INTO athlete_search(athlete_search) VALUES ('rebuild')")


def main() -> None:
    parser = argparse.ArgumentParser(description="Построить аналитическую витрину дашборда")
    parser.add_argument("--db", type=Path, default=DEFAULT_SOURCE, help="Исходная SQLite-база")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="Файл витрины")
    parser.add_argument("--force", action="store_true", help="Пересобрать даже без изменений")
    args = parser.parse_args()
    changed = build_dashboard(args.db, args.cache, force=args.force)
    if not changed:
        print("Витрина актуальна, пересборка не требуется")


if __name__ == "__main__":
    main()
