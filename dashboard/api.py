from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from typing import Iterator

from dashboard.build import DEFAULT_CACHE, DEFAULT_SOURCE
from dashboard.normalize import distance_display, fold
from dashboard.precompute import unpack_numbers
from dashboard.splits import race_segments

AGE_BANDS = ["under_18", "18_24", "25_34", "35_44", "45_54", "55_64", "65_plus", "unknown"]
DISTANCE_GROUPS = ["speed", "5", "10", "15", "21.1", "42.2", "trail", "other", "unknown"]
DISTANCE_BUCKETS = ("speed", "5", "10", "15", "21.1", "42.2", "trail")


class DashboardAPI:
    def __init__(self, source: Path = DEFAULT_SOURCE, cache: Path = DEFAULT_CACHE) -> None:
        self.source = source
        self.cache = cache

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(f"file:{self.cache.resolve()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA cache_size = -32768")
        connection.execute("PRAGMA temp_store = MEMORY")
        connection.execute("PRAGMA mmap_size = 134217728")
        try:
            yield connection
        finally:
            connection.close()

    def meta(self) -> dict:
        with self.connection() as connection:
            metadata = dict(connection.execute("SELECT key, value FROM meta"))
        min_year = metadata.pop("min_year", "")
        max_year = metadata.pop("max_year", "")
        cities = json.loads(metadata.pop("cities_json", "[]"))
        club_count = int(metadata.pop("club_count", 0))
        athlete_count = int(metadata.pop("athlete_count", 0))
        rows_with_club = int(metadata.pop("rows_with_club", 0))
        quality = {
            "raw_rows": int(metadata["raw_rows"]),
            "primary_rows": int(metadata["primary_rows"]),
            "multi_round_rows": int(metadata["multi_round_rows"]),
            "excluded_before_start": int(metadata["excluded_before_start"]),
            "corrected_relay_events": int(metadata["corrected_relay_events"]),
            "clubs": club_count,
            "athletes": athlete_count,
            "rows_with_club": rows_with_club,
        }
        return {
            **metadata,
            "min_year": int(min_year) if min_year else None,
            "max_year": int(max_year) if max_year else None,
            "cities": cities,
            "distance_groups": DISTANCE_GROUPS,
            "age_bands": AGE_BANDS,
            "quality": quality,
        }

    def clubs(self, search: str = "", limit: int = 30) -> list[dict]:
        limit = max(1, min(int(limit), 100))
        key = fold(search)
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT c.id, c.name, s.starts, s.athletes, s.first_year, s.last_year
                FROM clubs c JOIN club_stats s ON s.club_id = c.id
                WHERE (? = '' OR c.name_search LIKE ?)
                ORDER BY s.starts DESC, c.name LIMIT ?
                """,
                (key, f"%{key}%", limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def athletes(self, search: str = "", limit: int = 30) -> list[dict]:
        limit = max(1, min(int(limit), 100))
        key = fold(search)
        query = """
            SELECT a.id, a.name, a.gender, a.birth_year,
                   s.starts, s.first_year, s.last_year, c.name AS club
            FROM {source}
            LEFT JOIN clubs c ON c.id = s.main_club_id
            {condition}
            ORDER BY s.starts DESC, a.name LIMIT ?
        """
        ranked = "athlete_stats s CROSS JOIN athletes a ON a.id = s.athlete_id"
        pattern = f"%{key}%"
        with self.connection() as connection:
            if not key:
                rows = connection.execute(query.format(source=ranked, condition=""), (limit,))
                return [dict(row) for row in rows]
            if len(key) >= 3 and self._has_athlete_fts(connection):
                source = """
                    (SELECT rowid FROM athlete_search WHERE athlete_search MATCH ?) matches
                    CROSS JOIN athletes a ON a.rowid = matches.rowid
                    JOIN athlete_stats s ON s.athlete_id = a.id
                """
                phrase = '"' + key.replace('"', '""') + '"'
                rows = connection.execute(query.format(source=source, condition=""), (phrase, limit))
                return [dict(row) for row in rows]
            if len(key) < 3:
                # Short queries cannot use trigrams. Try the most active athletes first,
                # including every tie at the cutoff so the ranking stays exact.
                condition = """
                    WHERE a.name_search LIKE ? AND s.starts >= COALESCE((
                        SELECT starts FROM athlete_stats ORDER BY starts DESC LIMIT 1 OFFSET 1023
                    ), 0)
                """
                rows = connection.execute(
                    query.format(source=ranked, condition=condition), (pattern, limit)
                ).fetchall()
                if len(rows) == limit:
                    return [dict(row) for row in rows]
            # Rare short queries and snapshots without FTS can scan names first.
            rows = connection.execute(
                query.format(
                    source="athletes a CROSS JOIN athlete_stats s ON s.athlete_id = a.id",
                    condition="WHERE a.name_search LIKE ?",
                ),
                (pattern, limit),
            )
            return [dict(row) for row in rows]

    @staticmethod
    def _has_athlete_fts(connection: sqlite3.Connection) -> bool:
        return (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'athlete_search'"
            ).fetchone()
            is not None
        )

    def overview(self, params: dict) -> dict:
        start, end = self._period(params)
        kind = self._kind(params)
        distance_group = params.get("distance_group") or "all"
        city = params.get("city") or "all"
        filters = (kind, distance_group, city, start, end)
        with self.connection() as connection:
            yearly = self._fetch(
                connection,
                """
                SELECT * FROM overview_yearly
                WHERE kind = ? AND distance_group = ? AND city = ? AND year BETWEEN ? AND ?
                ORDER BY year
                """,
                list(filters),
            )
            club_rows = self._fetch(
                connection,
                """
                SELECT s.club_id AS id, c.name, s.starts, s.athletes
                FROM overview_clubs_yearly s
                JOIN clubs c ON c.id = s.club_id
                WHERE s.kind = ? AND s.distance_group = ? AND s.city = ?
                      AND s.year BETWEEN ? AND ?
                """,
                list(filters),
            )
            demographic_rows = self._fetch(
                connection,
                """
                SELECT age_band, gender, athletes FROM overview_demographics_yearly
                WHERE kind = ? AND distance_group = ? AND city = ? AND year BETWEEN ? AND ?
                """,
                list(filters),
            )
            race_rows = self._fetch(
                connection,
                """
                SELECT race_title, SUM(starts) AS starts, COUNT(*) AS editions
                FROM overview_races_yearly
                WHERE kind = ? AND distance_group = ? AND city = ? AND year BETWEEN ? AND ?
                      AND race_title != 'Красочный забег'
                GROUP BY race_title
                ORDER BY starts DESC, race_title
                """,
                list(filters),
            )
        athlete_sets = [self._ids(row["athletes"]) for row in yearly]
        club_sets = [self._ids(row["clubs"]) for row in yearly]
        race_sets = [self._ids(row["races"]) for row in yearly]
        annual = [
            {
                "year": row["year"],
                "starts": row["starts"],
                "athletes": len(athletes),
                "clubs": len(clubs),
                "races": len(races),
            }
            for row, athletes, clubs, races in zip(yearly, athlete_sets, club_sets, race_sets)
        ]
        summary = {
            "starts": sum(row["starts"] for row in yearly),
            "athletes": len(self._union(athlete_sets)),
            "clubs": len(self._union(club_sets)),
            "races": len(self._union(race_sets)),
            "finishes": sum(row["finishes"] for row in yearly),
        }
        grouped_clubs: dict[str, dict] = {}
        for row in club_rows:
            club = grouped_clubs.setdefault(
                row["id"], {"id": row["id"], "name": row["name"], "starts": 0, "_athletes": set()}
            )
            club["starts"] += row["starts"]
            club["_athletes"].update(self._ids(row["athletes"]))
        top_clubs = []
        for club in grouped_clubs.values():
            club["athletes"] = len(club.pop("_athletes"))
            top_clubs.append(club)
        metric = "athletes" if params.get("club_metric") == "athletes" else "starts"
        top_clubs.sort(key=lambda row: (-row[metric], row["name"]))
        grouped_demographics: dict[tuple[str, str], set] = {}
        for row in demographic_rows:
            key = (row["age_band"], row["gender"])
            grouped_demographics.setdefault(key, set()).update(self._ids(row["athletes"]))
        demographics = [
            {"age_band": age_band, "gender": gender, "athletes": len(athletes)}
            for (age_band, gender), athletes in grouped_demographics.items()
        ]
        return {
            "summary": summary,
            "annual": annual,
            "top_clubs": top_clubs[:30],
            "demographics": demographics,
            "races": race_rows,
            "cohorts": self._cohorts_from_yearly(
                [(row["year"], athletes) for row, athletes in zip(yearly, athlete_sets)]
            ),
        }

    def club(self, club_id: str, params: dict, *, roster: bool = True) -> dict:
        start, end = self._period(params)
        kind = self._kind(params)
        gender = params.get("gender") or "all"
        filters = (club_id, kind, gender, start, end)
        with self.connection() as connection:
            club = connection.execute("SELECT id, name FROM clubs WHERE id = ?", (club_id,)).fetchone()
            if club is None:
                raise KeyError("Клуб не найден")
            yearly = self._fetch(
                connection,
                """
                SELECT * FROM club_yearly
                WHERE club_id = ? AND kind = ? AND gender = ? AND year BETWEEN ? AND ?
                ORDER BY year
                """,
                list(filters),
            )
            demographic_rows = self._fetch(
                connection,
                """
                SELECT age_band, output_gender AS gender, athletes
                FROM club_demographics_yearly
                WHERE club_id = ? AND kind = ? AND gender = ? AND year BETWEEN ? AND ?
                """,
                list(filters),
            )
            distance_rows = self._fetch(
                connection,
                """
                SELECT distance_key, starts, finishes, athletes FROM club_distances_yearly
                WHERE club_id = ? AND kind = ? AND gender = ? AND year BETWEEN ? AND ?
                """,
                list(filters),
            )
            race_rows = self._fetch(
                connection,
                """
                SELECT race_id, race_title, event_date, year, starts, athletes
                FROM club_race_yearly
                WHERE club_id = ? AND kind = ? AND gender = ? AND year BETWEEN ? AND ?
                ORDER BY year, race_id
                """,
                list(filters),
            )
            performance_rows = []
            bucket_pace_rows = []
            if kind in {"run", "all"}:
                performance_rows = self._fetch(
                    connection,
                    """
                    SELECT year, distance_key, median_pace, finishers
                    FROM club_performance_yearly
                    WHERE club_id = ? AND kind = ? AND gender = ? AND year BETWEEN ? AND ?
                    ORDER BY year
                    """,
                    list(filters),
                )
                bucket_pace_rows = self._fetch(
                    connection,
                    """
                    SELECT year, distance_group AS bucket, pace_seconds
                    FROM starts
                    WHERE is_primary = 1 AND club_id = ?
                          AND (? = 'all' OR kind = ?)
                          AND (? = 'all' OR gender = ?)
                          AND year BETWEEN ? AND ?
                          AND distance_group IN ('speed', 'trail')
                          AND pace_seconds IS NOT NULL
                    """,
                    [club_id, kind, kind, gender, gender, start, end],
                )
            roster_rows = []
            if roster:
                roster_rows = self._fetch(
                    connection,
                    """
                    SELECT a.id, a.name, a.birth_year, SUM(r.starts) AS starts,
                           MAX(r.year) AS last_year, SUM(r.podiums) AS podiums,
                           MIN(r.best_place) AS best_place
                    FROM club_roster_yearly r
                    JOIN athletes a ON a.id = r.athlete_id
                    WHERE r.club_id = ? AND r.kind = ? AND r.gender = ?
                          AND r.year BETWEEN ? AND ?
                    GROUP BY a.id, a.name, a.birth_year
                    ORDER BY starts DESC, a.name LIMIT 25
                    """,
                    list(filters),
                )
            distance_profile = self._distance_profile(connection, club_id, kind, gender, start, end)
        athlete_sets = [self._ids(row["athletes"]) for row in yearly]
        newcomer_sets = [self._ids(row["newcomers"]) for row in yearly]
        annual = [
            {
                "year": row["year"],
                "starts": row["starts"],
                "athletes": len(athletes),
                "newcomers": len(newcomers),
            }
            for row, athletes, newcomers in zip(yearly, athlete_sets, newcomer_sets)
        ]
        summary = {
            "starts": sum(row["starts"] for row in yearly),
            "athletes": len(self._union(athlete_sets)),
            "races": len(self._union([self._ids(row["races"]) for row in yearly])),
            "finishes": sum(row["finishes"] for row in yearly),
            "podiums": sum(row["podiums"] for row in yearly),
            "medalists": len(self._union([self._ids(row["medalists"]) for row in yearly])),
        }
        grouped_demographics: dict[tuple[str, str], set] = {}
        for row in demographic_rows:
            key = (row["age_band"], row["gender"])
            grouped_demographics.setdefault(key, set()).update(self._ids(row["athletes"]))
        demographics = [
            {"age_band": age_band, "gender": gender_name, "athletes": len(athletes)}
            for (age_band, gender_name), athletes in grouped_demographics.items()
        ]
        grouped_distances: dict[str, dict] = {}
        for row in distance_rows:
            distance = grouped_distances.setdefault(
                row["distance_key"],
                {"distance_key": row["distance_key"], "starts": 0, "finishes": 0, "_athletes": set()},
            )
            distance["starts"] += row["starts"]
            distance["finishes"] += row["finishes"]
            distance["_athletes"].update(self._ids(row["athletes"]))
        distances = []
        for distance in grouped_distances.values():
            distance["athletes"] = len(distance.pop("_athletes"))
            distances.append(distance)
        distances.sort(key=lambda row: -row["starts"])
        grouped_events: dict[str, dict] = {}
        for row in race_rows:
            event = grouped_events.setdefault(
                row["race_title"],
                {
                    "race_title": row["race_title"],
                    "starts": 0,
                    "_yearly_athletes": {},
                },
            )
            event["starts"] += row["starts"]
            event["_yearly_athletes"].setdefault(row["year"], set()).update(
                self._ids(row["athletes"])
            )
        top_events = []
        for event in grouped_events.values():
            by_year = event.pop("_yearly_athletes")
            event["athletes"] = sum(len(athletes) for athletes in by_year.values())
            event["label"] = event["race_title"]
            top_events.append(event)
        top_events.sort(key=lambda row: (-row["athletes"], row["race_title"]))
        finish_counts: dict[str, int] = {}
        for row in performance_rows:
            if row["distance_key"] in DISTANCE_BUCKETS:
                finish_counts[row["distance_key"]] = (
                    finish_counts.get(row["distance_key"], 0) + row["finishers"]
                )
        bucket_yearly: dict[str, dict[int, list[int]]] = {}
        for row in bucket_pace_rows:
            bucket_yearly.setdefault(row["bucket"], {}).setdefault(row["year"], []).append(row["pace_seconds"])
        for bucket, years in bucket_yearly.items():
            finish_counts[bucket] = sum(len(paces) for paces in years.values())
        performance_distance = params.get("performance_distance")
        if not performance_distance or finish_counts.get(performance_distance) is None:
            performance_distance = None
        if not performance_distance and finish_counts:
            performance_distance = max(
                finish_counts, key=lambda key: (key == "10", finish_counts[key])
            )
        if performance_distance in bucket_yearly:
            performance = [
                {"year": year, "median_pace": round(median(paces)), "finishers": len(paces)}
                for year, paces in sorted(bucket_yearly[performance_distance].items())
            ]
        else:
            performance = [
                {
                    "year": row["year"],
                    "median_pace": row["median_pace"],
                    "finishers": row["finishers"],
                }
                for row in performance_rows
                if row["distance_key"] == performance_distance
            ]
        performance_options = [
            {"bucket": bucket, "finishers": finish_counts[bucket]}
            for bucket in DISTANCE_BUCKETS
            if finish_counts.get(bucket)
        ]
        return {
            "club": dict(club),
            "summary": summary,
            "annual": annual,
            "demographics": demographics,
            "distances": distances,
            "cohorts": self._cohorts_from_yearly(
                [(row["year"], athletes) for row, athletes in zip(yearly, athlete_sets)]
            ),
            "performance": performance,
            "performance_distance": performance_distance,
            "performance_options": performance_options,
            "distance_profile": distance_profile,
            "top_events": top_events,
            "roster": roster_rows,
        }

    def compare(self, first: str, second: str, params: dict) -> dict:
        if first == second:
            raise ValueError("Выберите два разных клуба")
        left = self.club(first, params, roster=False)
        right = self.club(second, params, roster=False)
        left_options = {row["bucket"] for row in left["performance_options"]}
        right_options = {row["bucket"] for row in right["performance_options"]}
        common = [
            bucket for bucket in DISTANCE_BUCKETS
            if bucket in left_options and bucket in right_options
        ]
        selected = params.get("performance_distance")
        if not selected or selected not in common:
            selected = "10" if "10" in common else (common[0] if common else None)
        if selected != left["performance_distance"] or selected != right["performance_distance"]:
            params = {**params, "performance_distance": selected}
            left = self.club(first, params, roster=False)
            right = self.club(second, params, roster=False)
        start, end = self._period(params)
        kind = self._kind(params)
        gender = params.get("gender") or "all"
        with self.connection() as connection:
            race_rows = self._fetch(
                connection,
                """
                SELECT club_id, race_id, race_title, event_date, starts, athletes
                FROM club_race_yearly
                WHERE club_id IN (?, ?) AND kind = ? AND gender = ? AND year BETWEEN ? AND ?
                """,
                [first, second, kind, gender, start, end],
            )
        grouped_races: dict[int, dict] = {}
        for row in race_rows:
            race = grouped_races.setdefault(
                row["race_id"],
                {
                    "race_id": row["race_id"],
                    "race_title": row["race_title"],
                    "event_date": row["event_date"],
                    first: {"starts": 0, "athletes": set()},
                    second: {"starts": 0, "athletes": set()},
                },
            )
            race[row["club_id"]]["starts"] += row["starts"]
            race[row["club_id"]]["athletes"].update(self._ids(row["athletes"]))
        shared = []
        for race in grouped_races.values():
            if not race[first]["starts"] or not race[second]["starts"]:
                continue
            shared.append(
                {
                    "race_id": race["race_id"],
                    "race_title": race["race_title"],
                    "event_date": race["event_date"],
                    "first_starts": race[first]["starts"],
                    "second_starts": race[second]["starts"],
                    "first_athletes": len(race[first]["athletes"]),
                    "second_athletes": len(race[second]["athletes"]),
                }
            )
        shared.sort(key=lambda row: row["event_date"], reverse=True)
        return {
            "first": left,
            "second": right,
            "common_distances": common,
            "performance_distance": selected,
            "shared_races": shared[:40],
        }

    def _distance_profile(
        self, connection: sqlite3.Connection, club_id: str, kind: str, gender: str, start: int, end: int
    ) -> list[dict]:
        rows = connection.execute(
            """
            SELECT distance_group AS bucket, COUNT(*) AS starts,
                   COUNT(DISTINCT athlete_id) AS athletes
            FROM starts
            WHERE is_primary = 1 AND club_id = ?
                  AND (? = 'all' OR kind = ?)
                  AND (? = 'all' OR gender = ?)
                  AND year BETWEEN ? AND ?
                  AND distance_group IN ('speed', '5', '10', '15', '21.1', '42.2', 'trail')
            GROUP BY distance_group
            """,
            (club_id, kind, kind, gender, gender, start, end),
        ).fetchall()
        counts = {row["bucket"]: row for row in rows}
        return [
            {
                "bucket": bucket,
                "starts": counts[bucket]["starts"] if bucket in counts else 0,
                "athletes": counts[bucket]["athletes"] if bucket in counts else 0,
            }
            for bucket in DISTANCE_BUCKETS
        ]

    def athlete(self, athlete_id: str, params: dict) -> dict:
        requested = dict(params)
        requested["kind"] = requested.get("kind", "all")
        where, values = self._where({**requested, "athlete_id": athlete_id})
        with self.connection() as connection:
            info = connection.execute(
                """
                SELECT a.id, a.name, a.gender, a.birth_year, s.starts AS total_starts,
                       s.finishes AS total_finishes, s.podiums AS total_podiums,
                       s.first_year, s.last_year, c.name AS main_club
                FROM athletes a JOIN athlete_stats s ON s.athlete_id = a.id
                LEFT JOIN clubs c ON c.id = s.main_club_id WHERE a.id = ?
                """,
                (athlete_id,),
            ).fetchone()
            if info is None:
                raise KeyError("Спортсмен не найден")
            results = self._fetch(
                connection,
                f"""
                SELECT s.result_id, s.event_id, s.race_id, s.race_slug, s.race_title,
                       s.event_label, s.event_date, s.year, s.city, s.distance_key,
                       s.distance_km, s.distance_group, s.kind, s.stage, s.finish_time_seconds, s.pace_seconds,
                       s.overall_place, s.overall_total, s.gender_place, s.gender_total,
                       s.age_group, s.age_group_place, s.age_group_total, c.name AS club
                FROM starts s LEFT JOIN clubs c ON c.id = s.club_id
                WHERE {where} ORDER BY s.event_date, s.result_id
                """,
                values,
            )
            annual = self._fetch(
                connection,
                f"""
                SELECT year, COUNT(*) AS starts, SUM(finish_time_seconds IS NOT NULL) AS finishes,
                       SUM(overall_place <= 3) AS podiums
                FROM starts s WHERE {where} GROUP BY year ORDER BY year
                """,
                values,
            )
            clubs = self._fetch(
                connection,
                f"""
                SELECT c.id, c.name, COUNT(*) AS starts, MIN(s.year) AS first_year,
                       MAX(s.year) AS last_year
                FROM starts s JOIN clubs c ON c.id = s.club_id
                WHERE {where} AND s.club_id IS NOT NULL
                GROUP BY c.id, c.name ORDER BY starts DESC
                """,
                values,
            )
        for row in results:
            row["distance_name"] = distance_display(row["distance_key"])
            total = row["overall_total"]
            place = row["overall_place"]
            row["percentile"] = (
                round(100 * (total - place) / (total - 1), 1)
                if total and place and total > 1
                else None
            )
        return {
            "athlete": dict(info),
            "summary": {
                "starts": len(results),
                "finishes": sum(bool(row["finish_time_seconds"]) for row in results),
                "podiums": sum(bool(row["overall_place"] and row["overall_place"] <= 3) for row in results),
                "races": len({row["race_id"] for row in results}),
            },
            "results": results,
            "annual": annual,
            "clubs": clubs,
        }

    def splits(self, result_id: int) -> dict:
        with self.connection() as connection:
            result = connection.execute(
                """
                SELECT s.result_id, s.race_title, s.event_label, s.event_date, s.name,
                       s.distance_km, s.finish_time_seconds, s.overall_place
                FROM starts s WHERE s.result_id = ?
                """,
                (result_id,),
            ).fetchone()
        if result is None:
            raise KeyError("Результат не найден")
        connection = sqlite3.connect(f"file:{self.source.resolve()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            rows = connection.execute(
                """
                SELECT checkpoint, time_seconds, overall_place
                FROM splits WHERE result_id = ? ORDER BY checkpoint_order, id
                """,
                (result_id,),
            ).fetchall()
        finally:
            connection.close()
        return {
            "result": dict(result),
            "splits": race_segments(
                [dict(row) for row in rows], result["distance_km"],
                result["finish_time_seconds"], result["overall_place"],
            ),
        }

    def _period(self, params: dict) -> tuple[int, int]:
        current = self.meta()["max_year"]
        start = int(params.get("from") or 2018)
        end = int(params.get("to") or current)
        if start < 2018 or end > current or start > end:
            raise ValueError("Некорректный диапазон лет")
        return start, end

    @staticmethod
    def _kind(params: dict) -> str:
        kind = params.get("kind") or "run"
        if kind not in {"all", "run", "relay", "walk", "other"}:
            raise ValueError("Неизвестный формат старта")
        return kind

    def _where(self, params: dict) -> tuple[str, list]:
        start, end = self._period(params)
        conditions = ["s.is_primary = 1", "s.year BETWEEN ? AND ?"]
        values: list = [start, end]
        kind = self._kind(params)
        if kind != "all":
            conditions.append("s.kind = ?")
            values.append(kind)
        for parameter, column in (
            ("distance_group", "s.distance_group"),
            ("distance_key", "s.distance_key"),
            ("city", "s.city"),
            ("club_id", "s.club_id"),
            ("athlete_id", "s.athlete_id"),
            ("gender", "s.gender"),
        ):
            value = params.get(parameter)
            if value and value != "all":
                conditions.append(f"{column} = ?")
                values.append(value)
        return " AND ".join(conditions), values

    @staticmethod
    def _ids(value: bytes) -> set[int]:
        return set(unpack_numbers(value))

    @staticmethod
    def _union(groups: list[set[int]]) -> set[int]:
        result: set[int] = set()
        for group in groups:
            result.update(group)
        return result

    @staticmethod
    def _cohorts_from_yearly(yearly: list[tuple[int, set[int]]]) -> list[dict]:
        cohorts: dict[int, set[int]] = {}
        seen: set[int] = set()
        rows = []
        for year, active_athletes in yearly:
            for cohort, members in cohorts.items():
                active = len(members & active_athletes)
                if active:
                    rows.append(
                        {
                            "cohort": cohort,
                            "size": len(members),
                            "year": year,
                            "active": active,
                            "share": int(1000 * active / len(members) + 0.5) / 10,
                        }
                    )
            newcomers = active_athletes - seen
            if newcomers:
                cohorts[year] = newcomers
                rows.append(
                    {
                        "cohort": year,
                        "size": len(newcomers),
                        "year": year,
                        "active": len(newcomers),
                        "share": 100.0,
                    }
                )
            seen.update(active_athletes)
        rows.sort(key=lambda row: (row["cohort"], row["year"]))
        return rows

    @staticmethod
    def _fetch(connection: sqlite3.Connection, query: str, values: list) -> list[dict]:
        return [dict(row) for row in connection.execute(query, values).fetchall()]
