from __future__ import annotations

import sqlite3
from array import array
from statistics import median
from typing import Iterable


def pack_numbers(values: Iterable[int]) -> bytes:
    return array("I", sorted(values)).tobytes()


def unpack_numbers(value: bytes) -> array:
    numbers = array("I")
    numbers.frombytes(value)
    return numbers


def precompute(connection: sqlite3.Connection) -> None:
    _overview(connection)
    print("Готовые статистики общего обзора рассчитаны", flush=True)
    _clubs(connection)
    print("Готовые статистики клубов рассчитаны", flush=True)


def _overview(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE overview_yearly (
            kind TEXT NOT NULL,
            distance_group TEXT NOT NULL,
            city TEXT NOT NULL,
            year INTEGER NOT NULL,
            starts INTEGER NOT NULL,
            finishes INTEGER NOT NULL,
            athletes BLOB NOT NULL,
            clubs BLOB NOT NULL,
            races BLOB NOT NULL,
            PRIMARY KEY (kind, distance_group, city, year)
        ) WITHOUT ROWID;
        CREATE TABLE overview_demographics_yearly (
            kind TEXT NOT NULL,
            distance_group TEXT NOT NULL,
            city TEXT NOT NULL,
            year INTEGER NOT NULL,
            age_band TEXT NOT NULL,
            gender TEXT NOT NULL,
            athletes BLOB NOT NULL,
            PRIMARY KEY (kind, distance_group, city, year, age_band, gender)
        ) WITHOUT ROWID;
        CREATE TABLE overview_distances_yearly (
            kind TEXT NOT NULL,
            distance_group TEXT NOT NULL,
            city TEXT NOT NULL,
            year INTEGER NOT NULL,
            output_group TEXT NOT NULL,
            starts INTEGER NOT NULL,
            PRIMARY KEY (kind, distance_group, city, year, output_group)
        ) WITHOUT ROWID;
        CREATE TABLE overview_clubs_yearly (
            kind TEXT NOT NULL,
            distance_group TEXT NOT NULL,
            city TEXT NOT NULL,
            year INTEGER NOT NULL,
            club_id TEXT NOT NULL,
            starts INTEGER NOT NULL,
            athletes BLOB NOT NULL,
            PRIMARY KEY (kind, distance_group, city, year, club_id)
        ) WITHOUT ROWID;
        """
    )
    yearly = {}
    demographics = {}
    distances = {}
    clubs = {}
    query = """
        SELECT s.year, s.kind, s.distance_group, s.city, s.club_id,
               s.race_id, s.age_band, s.gender, s.finish_time_seconds,
               a.rowid AS athlete_number, c.rowid AS club_number
        FROM starts s
        LEFT JOIN athletes a ON a.id = s.athlete_id
        LEFT JOIN clubs c ON c.id = s.club_id
        WHERE s.is_primary = 1
    """
    for row in connection.execute(query):
        kinds = (row["kind"], "all")
        groups = (row["distance_group"], "all")
        cities = (row["city"], "all") if row["city"] is not None else ("all",)
        athlete = row["athlete_number"]
        club_number = row["club_number"]
        finished = row["finish_time_seconds"] is not None
        for kind in kinds:
            for group in groups:
                for city in cities:
                    key = (kind, group, city, row["year"])
                    stats = yearly.setdefault(key, [0, 0, set(), set(), set()])
                    stats[0] += 1
                    stats[1] += finished
                    stats[4].add(row["race_id"])
                    if athlete is not None:
                        stats[2].add(athlete)
                    if club_number is not None:
                        stats[3].add(club_number)
                    distance_key = (*key, row["distance_group"])
                    distances[distance_key] = distances.get(distance_key, 0) + 1
                    if athlete is not None:
                        demographic_key = (*key, row["age_band"], row["gender"] or "unknown")
                        demographics.setdefault(demographic_key, set()).add(athlete)
                    if row["club_id"] is not None:
                        club_key = (*key, row["club_id"])
                        club_stats = clubs.setdefault(club_key, [0, set()])
                        club_stats[0] += 1
                        if athlete is not None:
                            club_stats[1].add(athlete)
    connection.executemany(
        """
        INSERT INTO overview_yearly (
            kind, distance_group, city, year, starts, finishes, athletes, clubs, races
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            (*key, stats[0], stats[1], pack_numbers(stats[2]), pack_numbers(stats[3]), pack_numbers(stats[4]))
            for key, stats in yearly.items()
        ),
    )
    connection.executemany(
        """
        INSERT INTO overview_demographics_yearly (
            kind, distance_group, city, year, age_band, gender, athletes
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        ((*key, pack_numbers(athletes)) for key, athletes in demographics.items()),
    )
    connection.executemany(
        """
        INSERT INTO overview_distances_yearly (
            kind, distance_group, city, year, output_group, starts
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        ((*key, starts) for key, starts in distances.items()),
    )
    connection.executemany(
        """
        INSERT INTO overview_clubs_yearly (
            kind, distance_group, city, year, club_id, starts, athletes
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        ((*key, stats[0], pack_numbers(stats[1])) for key, stats in clubs.items()),
    )


def _clubs(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE club_yearly (
            club_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            gender TEXT NOT NULL,
            year INTEGER NOT NULL,
            starts INTEGER NOT NULL,
            finishes INTEGER NOT NULL,
            podiums INTEGER NOT NULL,
            athletes BLOB NOT NULL,
            races BLOB NOT NULL,
            medalists BLOB NOT NULL,
            newcomers BLOB NOT NULL,
            PRIMARY KEY (club_id, kind, gender, year)
        ) WITHOUT ROWID;
        CREATE TABLE club_demographics_yearly (
            club_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            gender TEXT NOT NULL,
            year INTEGER NOT NULL,
            age_band TEXT NOT NULL,
            output_gender TEXT NOT NULL,
            athletes BLOB NOT NULL,
            PRIMARY KEY (club_id, kind, gender, year, age_band, output_gender)
        ) WITHOUT ROWID;
        CREATE TABLE club_distances_yearly (
            club_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            gender TEXT NOT NULL,
            year INTEGER NOT NULL,
            distance_key TEXT NOT NULL,
            starts INTEGER NOT NULL,
            finishes INTEGER NOT NULL,
            athletes BLOB NOT NULL,
            PRIMARY KEY (club_id, kind, gender, year, distance_key)
        ) WITHOUT ROWID;
        CREATE TABLE club_performance_yearly (
            club_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            gender TEXT NOT NULL,
            year INTEGER NOT NULL,
            distance_key TEXT NOT NULL,
            median_pace INTEGER NOT NULL,
            finishers INTEGER NOT NULL,
            PRIMARY KEY (club_id, kind, gender, year, distance_key)
        ) WITHOUT ROWID;
        CREATE TABLE club_race_yearly (
            club_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            gender TEXT NOT NULL,
            year INTEGER NOT NULL,
            race_id INTEGER NOT NULL,
            race_title TEXT NOT NULL,
            event_date TEXT NOT NULL,
            starts INTEGER NOT NULL,
            athletes BLOB NOT NULL,
            PRIMARY KEY (club_id, kind, gender, year, race_id)
        ) WITHOUT ROWID;
        CREATE TABLE club_roster_yearly (
            club_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            gender TEXT NOT NULL,
            year INTEGER NOT NULL,
            athlete_id TEXT NOT NULL,
            starts INTEGER NOT NULL,
            podiums INTEGER NOT NULL,
            best_place INTEGER,
            PRIMARY KEY (club_id, kind, gender, year, athlete_id)
        ) WITHOUT ROWID;
        """
    )
    yearly = {}
    demographics = {}
    distances = {}
    performance = {}
    races = {}
    query = """
        SELECT s.club_id, s.year, s.kind, s.gender, s.distance_key,
               s.race_id, s.race_title, s.event_date, s.age_band,
               s.finish_time_seconds, s.pace_seconds, s.overall_place,
               s.athlete_id, a.rowid AS athlete_number, ca.first_year AS club_first_year
        FROM starts s
        LEFT JOIN athletes a ON a.id = s.athlete_id
        LEFT JOIN club_athletes ca ON ca.club_id = s.club_id AND ca.athlete_id = s.athlete_id
        WHERE s.is_primary = 1 AND s.club_id IS NOT NULL
    """
    for row in connection.execute(query):
        kinds = (row["kind"], "all")
        genders = (row["gender"], "all") if row["gender"] is not None else ("all",)
        athlete = row["athlete_number"]
        podium = row["overall_place"] is not None and row["overall_place"] <= 3
        finished = row["finish_time_seconds"] is not None
        newcomer = athlete is not None and row["club_first_year"] == row["year"]
        for kind in kinds:
            for gender in genders:
                key = (row["club_id"], kind, gender, row["year"])
                stats = yearly.setdefault(key, [0, 0, 0, set(), set(), set(), set()])
                stats[0] += 1
                stats[1] += finished
                stats[2] += podium
                stats[4].add(row["race_id"])
                if athlete is not None:
                    stats[3].add(athlete)
                    if podium:
                        stats[5].add(athlete)
                    if newcomer:
                        stats[6].add(athlete)
                    demographic_key = (*key, row["age_band"], row["gender"] or "unknown")
                    demographics.setdefault(demographic_key, set()).add(athlete)
                distance_key = (*key, row["distance_key"])
                distance_stats = distances.setdefault(distance_key, [0, 0, set()])
                distance_stats[0] += 1
                distance_stats[1] += finished
                if athlete is not None:
                    distance_stats[2].add(athlete)
                race_key = (*key, row["race_id"])
                race_stats = races.setdefault(
                    race_key, [row["race_title"], row["event_date"], 0, set()]
                )
                race_stats[2] += 1
                if athlete is not None:
                    race_stats[3].add(athlete)
                if (
                    row["kind"] == "run"
                    and row["pace_seconds"] is not None
                    and 60 <= row["pace_seconds"] <= 1800
                ):
                    performance.setdefault(distance_key, []).append(row["pace_seconds"])
    connection.executemany(
        """
        INSERT INTO club_yearly (
            club_id, kind, gender, year, starts, finishes, podiums,
            athletes, races, medalists, newcomers
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            (
                *key, stats[0], stats[1], stats[2], pack_numbers(stats[3]),
                pack_numbers(stats[4]), pack_numbers(stats[5]), pack_numbers(stats[6]),
            )
            for key, stats in yearly.items()
        ),
    )
    connection.executemany(
        """
        INSERT INTO club_demographics_yearly (
            club_id, kind, gender, year, age_band, output_gender, athletes
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        ((*key, pack_numbers(athletes)) for key, athletes in demographics.items()),
    )
    connection.executemany(
        """
        INSERT INTO club_distances_yearly (
            club_id, kind, gender, year, distance_key, starts, finishes, athletes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ((*key, stats[0], stats[1], pack_numbers(stats[2])) for key, stats in distances.items()),
    )
    connection.executemany(
        """
        INSERT INTO club_performance_yearly (
            club_id, kind, gender, year, distance_key, median_pace, finishers
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            (*key, round(median(paces)), len(paces))
            for key, paces in performance.items()
        ),
    )
    connection.executemany(
        """
        INSERT INTO club_race_yearly (
            club_id, kind, gender, year, race_id, race_title, event_date, starts, athletes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            (*key, stats[0], stats[1], stats[2], pack_numbers(stats[3]))
            for key, stats in races.items()
        ),
    )
    connection.execute(
        """
        WITH expanded AS (
            SELECT club_id, year, kind, gender AS gender_filter, athlete_id,
                   overall_place
            FROM starts
            WHERE is_primary = 1 AND club_id IS NOT NULL
                  AND athlete_id IS NOT NULL AND gender IS NOT NULL
            UNION ALL
            SELECT club_id, year, kind, 'all', athlete_id, overall_place
            FROM starts
            WHERE is_primary = 1 AND club_id IS NOT NULL AND athlete_id IS NOT NULL
            UNION ALL
            SELECT club_id, year, 'all', gender, athlete_id, overall_place
            FROM starts
            WHERE is_primary = 1 AND club_id IS NOT NULL
                  AND athlete_id IS NOT NULL AND gender IS NOT NULL
            UNION ALL
            SELECT club_id, year, 'all', 'all', athlete_id, overall_place
            FROM starts
            WHERE is_primary = 1 AND club_id IS NOT NULL AND athlete_id IS NOT NULL
        )
        INSERT INTO club_roster_yearly (
            club_id, kind, gender, year, athlete_id, starts, podiums, best_place
        )
        SELECT club_id, kind, gender_filter, year, athlete_id,
               COUNT(*) AS starts,
               COALESCE(SUM(overall_place <= 3), 0) AS podiums,
               MIN(overall_place) AS best_place
        FROM expanded
        GROUP BY club_id, kind, gender_filter, year, athlete_id
        """
    )
