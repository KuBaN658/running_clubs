import base64
import http.client
import sqlite3
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path

from dashboard.api import DashboardAPI
from dashboard.build import build_dashboard, needs_build
from dashboard.server import DashboardServer, Handler
from dashboard.splits import race_segments
from dashboard.normalize import (
    ClubNormalizer,
    base_category,
    birth_date_interval,
    classify_kind,
    distance_key,
    estimated_birth_year,
    intersect_birth_date_intervals,
    parse_distance,
    stage_of,
)
from runc_scraper.db import connect, upsert_event, upsert_finisher, upsert_race


class NormalizationTests(unittest.TestCase):
    def test_fox_hill_age_ranges_keep_distance(self) -> None:
        self.assertEqual(parse_distance("6 км (Ж20-22, Ж23-34)", None), 6)
        self.assertEqual(parse_distance("8 км (М20-22, М23-34)", None), 8)
        self.assertEqual(base_category("6 км (Ж20-22, Ж23-34)"), "")
        self.assertEqual(base_category("6 км (М35+)"), "")

    def test_relay_legs_are_converted_to_total_distance(self) -> None:
        self.assertEqual(parse_distance("Эстафета 4 х 1 км", 1), 4)

    def test_standard_distances_are_aligned(self) -> None:
        self.assertEqual(distance_key(21.0975), "21.1")
        self.assertEqual(distance_key(21.1), "21.1")
        self.assertEqual(distance_key(42.195), "42.2")

    def test_team_and_mislabeled_individual_relays_are_separated(self) -> None:
        self.assertEqual(classify_kind("relay", total=60, with_age=0, with_gender=0), "relay")
        self.assertEqual(classify_kind("relay", total=100, with_age=99, with_gender=100), "run")

    def test_stage_and_competition_category(self) -> None:
        self.assertEqual(stage_of("60 м финал (жен.)"), "final")
        self.assertEqual(stage_of("60 м отборочный (жен.)"), "qualification")
        self.assertEqual(stage_of("60 м полуфинал (жен.)"), "semifinal")
        self.assertEqual(base_category("60 м финал (жен.)"), base_category("60 м отборочный (жен.)"))

    def test_club_aliases_are_conservative(self) -> None:
        normalizer = ClubNormalizer(Path("dashboard/club_aliases.json"))
        first, _ = normalizer.normalize("RUNLABClub")
        second, _ = normalizer.normalize("Беговой клуб Runlab")
        unrelated, _ = normalizer.normalize("Runlab Moscow")
        self.assertEqual(first, second)
        self.assertNotEqual(first, unrelated)

    def test_birth_date_interval_uses_the_exact_event_date(self) -> None:
        self.assertEqual(
            birth_date_interval("2025-06-15", 30),
            (date(1994, 6, 16), date(1995, 6, 15)),
        )
        self.assertEqual(
            birth_date_interval("2024-02-29", 30),
            (date(1993, 3, 1), date(1994, 2, 28)),
        )

    def test_birth_date_intervals_join_one_person_and_split_disjoint_people(self) -> None:
        interval = birth_date_interval("2025-04-06", 43)
        for event_date, age in (("2025-07-19", 44), ("2026-10-11", 45)):
            interval = intersect_birth_date_intervals(
                interval, birth_date_interval(event_date, age)
            )
        self.assertEqual(interval, (date(1981, 4, 7), date(1981, 7, 19)))
        self.assertEqual(estimated_birth_year(interval), 1981)
        self.assertIsNone(
            intersect_birth_date_intervals(
                birth_date_interval("2025-06-15", 45),
                birth_date_interval("2025-06-15", 25),
            )
        )


class RaceSegmentTests(unittest.TestCase):
    def test_marathon_keeps_40_km_and_adds_finish_from_result(self) -> None:
        rows = [
            {"checkpoint": "35KM", "time_seconds": 6300, "overall_place": 10},
            {"checkpoint": "40,00 км", "time_seconds": 7300, "overall_place": 12},
        ]
        segments = race_segments(rows, 42.195, 7800, 14)
        self.assertEqual(segments[-2], {
            "start_km": 35, "end_km": 40, "time_seconds": 1000,
            "pace_seconds": 200, "overall_place": 12,
        })
        self.assertEqual(segments[-1]["start_km"], 40)
        self.assertEqual(segments[-1]["end_km"], 42.195)
        self.assertEqual(segments[-1]["time_seconds"], 500)
        self.assertAlmostEqual(segments[-1]["pace_seconds"], 500 / 2.195)
        self.assertEqual(segments[-1]["overall_place"], 14)
        self.assertEqual(race_segments(rows[:1], 42.195, 7800, 14)[-1]["start_km"], 35)

    def test_explicit_finish_and_results_without_finish(self) -> None:
        rows = [
            {"checkpoint": "5K", "time_seconds": 1500, "overall_place": None},
            {"checkpoint": "Full Course", "time_seconds": 3200, "overall_place": 10},
        ]
        segments = race_segments(rows, 10, 3150, 9)
        self.assertEqual([segment["time_seconds"] for segment in segments], [1500, 1700])
        self.assertEqual([segment["pace_seconds"] for segment in segments], [300, 340])
        self.assertEqual(segments[-1]["overall_place"], 10)
        self.assertEqual(len(race_segments(rows[:1], 10, None, None)), 1)
        self.assertEqual(race_segments([], 10, 3150, 9), [])


class DashboardBuildTests(unittest.TestCase):
    def test_build_selects_final_and_normalizes_event_types(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            cache = root / "cache.sqlite"
            connection = connect(source)
            race_id = upsert_race(
                connection,
                slug="speed",
                title="Скорость",
                city="Москва",
                start_date="2026-11-21",
                end_date=None,
                source_url="https://results.runc.run/event/speed/overview/",
            )
            qualification = upsert_event(
                connection, race_id=race_id, source_distance_id=1,
                title="Скорость", event_date="2026-11-21", city="Москва",
                distance_km=.06, distance_label="60 м отборочный (жен.)", discipline="run",
            )
            final = upsert_event(
                connection, race_id=race_id, source_distance_id=2,
                title="Скорость", event_date="2026-11-21", city="Москва",
                distance_km=.06, distance_label="60 м финал (жен.)", discipline="run",
            )
            upsert_finisher(
                connection, event_id=qualification, name="Баранова Анна", gender="F", age=26,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=7, overall_place=1,
            )
            final_id = upsert_finisher(
                connection, event_id=final, name="Баранова Анна", gender="F", age=26,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=8, overall_place=2,
            )
            previous_race = upsert_race(
                connection, slug="speed-2025", title="Скорость", city="Москва",
                start_date="2025-11-21", end_date=None,
                source_url="https://results.runc.run/event/speed-2025/overview/",
            )
            previous_event = upsert_event(
                connection, race_id=previous_race, source_distance_id=1,
                title="Скорость", event_date="2025-11-21", city="Москва",
                distance_km=.06, distance_label="60 м (жен.)", discipline="run",
            )
            upsert_finisher(
                connection, event_id=previous_event, name="Сидорова Анна", gender="F", age=30,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=9, overall_place=1,
            )
            color_race = upsert_race(
                connection, slug="color-2025", title="Красочный забег", city="Москва",
                start_date="2025-11-22", end_date=None,
                source_url="https://results.runc.run/event/color-2025/overview/",
            )
            color_event = upsert_event(
                connection, race_id=color_race, source_distance_id=1,
                title="Красочный забег", event_date="2025-11-22", city="Москва",
                distance_km=5.0, distance_label="5 км", discipline="run",
            )
            upsert_finisher(
                connection, event_id=color_event, name="Иванов Иван", gender="M", age=30,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=1200, overall_place=1,
            )
            relay_race = upsert_race(
                connection, slug="relay", title="Эстафета", city="Москва",
                start_date="2026-11-22", end_date=None,
                source_url="https://results.runc.run/event/relay/overview/",
            )
            relay = upsert_event(
                connection, race_id=relay_race, source_distance_id=3,
                title="Эстафета", event_date="2026-11-22", city="Москва",
                distance_km=None, distance_label="Эстафета 4 х 1 км", discipline="relay",
            )
            connection.execute("UPDATE results SET club = 'Runlab' WHERE id = ?", (final_id,))
            upsert_finisher(
                connection, event_id=relay, name="Команда 1", gender=None, age=None,
                bib_number="team", country=None, pace_seconds=None,
                finish_time_seconds=1000, overall_place=1,
            )
            connection.commit()
            connection.close()

            self.assertTrue(build_dashboard(source, cache, force=True))
            self.assertFalse(needs_build(source, cache))
            stored = sqlite3.connect(cache)
            stored.row_factory = sqlite3.Row
            indexes = {row[1] for row in stored.execute("PRAGMA index_list('athlete_stats')")}
            self.assertIn("ix_athlete_stats_athlete", indexes)
            primary = stored.execute(
                "SELECT * FROM starts WHERE kind = 'run' AND is_primary = 1 AND year = 2026"
            ).fetchall()
            self.assertEqual(len(primary), 1)
            self.assertEqual(primary[0]["result_id"], final_id)
            self.assertEqual(primary[0]["stage"], "final")
            team = stored.execute("SELECT * FROM starts WHERE kind = 'relay'").fetchone()
            self.assertEqual(team["distance_km"], 4)
            self.assertIsNone(team["athlete_id"])
            self.assertIsNotNone(team["club_id"])
            club_id = primary[0]["club_id"]
            stored.close()

            api = DashboardAPI(source, cache)
            overview = api.overview({"from": "2026", "to": "2026"})
            self.assertEqual(
                overview["summary"],
                {"starts": 1, "athletes": 1, "clubs": 1, "races": 1, "finishes": 1},
            )
            self.assertEqual(overview["top_clubs"][0]["starts"], 1)
            self.assertEqual(overview["demographics"][0]["athletes"], 1)
            self.assertEqual(overview["cohorts"][0]["share"], 100.0)
            self.assertEqual(
                overview["races"],
                [{"race_title": "Скорость", "starts": 1, "editions": 1}],
            )
            self.assertEqual(
                api.overview({})["races"],
                [{"race_title": "Скорость", "starts": 2, "editions": 2}],
            )
            self.assertEqual(
                api.overview({"from": "2026", "to": "2026", "gender": "M"})["summary"]["starts"],
                1,
            )

            profile = api.club(club_id, {"from": "2026", "to": "2026"})
            self.assertEqual(profile["summary"]["podiums"], 1)
            self.assertEqual(profile["summary"]["medalists"], 1)
            self.assertEqual(profile["annual"][0]["newcomers"], 1)
            self.assertEqual(profile["performance"][0]["median_pace"], 133)
            self.assertEqual(profile["roster"][0]["starts"], 1)
            self.assertEqual(
                api.club(club_id, {"from": "2026", "to": "2026", "gender": "M"})["summary"]["starts"],
                0,
            )
            self.assertEqual(api.athletes("баранова")[0]["name"], "Баранова Анна")
            self.assertEqual(api.athletes("бар")[0]["name"], "Баранова Анна")
            self.assertEqual(api.athletes("б")[0]["name"], "Баранова Анна")
            self.assertEqual(
                api.athletes("баранова"),
                [row for row in api.athletes("") if row["name"] == "Баранова Анна"],
            )
            self.assertEqual(api.athletes("нет такого"), [])

    def test_athlete_search_handles_quotes_and_many_matches(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache.sqlite"
            connection = sqlite3.connect(cache)
            connection.executescript(
                """
                CREATE TABLE clubs (id TEXT PRIMARY KEY, name TEXT NOT NULL);
                CREATE TABLE athletes (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, name_search TEXT NOT NULL,
                    gender TEXT, birth_year INTEGER
                );
                CREATE TABLE athlete_stats (
                    athlete_id TEXT PRIMARY KEY, starts INTEGER,
                    first_year INTEGER, last_year INTEGER, main_club_id TEXT
                );
                CREATE VIRTUAL TABLE athlete_search USING fts5(
                    name_search, content='athletes', content_rowid='rowid', tokenize='trigram'
                );
                """
            )
            total = connection.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER) + 100
            connection.executemany(
                "INSERT INTO athletes (id, name, name_search, gender, birth_year) VALUES (?, ?, ?, 'F', 1990)",
                [(f"a{i}", f"Тестова Анна {i:05d}", f"тестова анна {i:05d}") for i in range(total)],
            )
            connection.executemany(
                "INSERT INTO athlete_stats (athlete_id, starts, first_year, last_year) VALUES (?, 1, 2026, 2026)",
                [(f"a{i}",) for i in range(total)],
            )
            connection.execute(
                "INSERT INTO athlete_search(rowid, name_search) SELECT rowid, name_search FROM athletes"
            )
            connection.commit()
            connection.close()

            api = DashboardAPI(Path(folder) / "missing.sqlite", cache)
            matches = api.athletes("тестова")
            self.assertEqual(len(matches), 30)
            self.assertEqual(matches[0]["name"], "Тестова Анна 00000")
            self.assertEqual(api.athletes('тестова"'), [])

    def test_club_top_events_sums_athletes_across_years(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            cache = root / "cache.sqlite"
            connection = connect(source)
            editions = [
                ("speed-2025", "2025-11-21", [("Петров Пётр", 30)]),
                ("speed-2026-11", "2026-11-21", [("Петров Пётр", 31), ("Иванов Иван", 30)]),
                (
                    "speed-2026-12", "2026-12-12",
                    [("Петров Пётр", 31), ("Иванов Иван", 30), ("Сидоров Олег", 28)],
                ),
            ]
            for slug, event_date, athletes in editions:
                race_id = upsert_race(
                    connection, slug=slug, title="Скорость", city="Москва",
                    start_date=event_date, end_date=None,
                    source_url=f"https://results.runc.run/event/{slug}/overview/",
                )
                event_id = upsert_event(
                    connection, race_id=race_id, source_distance_id=1,
                    title="Скорость", event_date=event_date, city="Москва",
                    distance_km=10.0, distance_label="10 км", discipline="run",
                )
                for index, (name, age) in enumerate(athletes, start=1):
                    upsert_finisher(
                        connection, event_id=event_id, name=name, gender="M", age=age,
                        bib_number=str(index), country="Россия", pace_seconds=300,
                        finish_time_seconds=3000, overall_place=index,
                    )
                connection.execute(
                    "UPDATE results SET club = 'Runlab' WHERE event_id = ?", (event_id,)
                )
                if slug == "speed-2026-12":
                    extra_event = upsert_event(
                        connection, race_id=race_id, source_distance_id=2,
                        title="Скорость", event_date=event_date, city="Москва",
                        distance_km=5.0, distance_label="5 км", discipline="run",
                    )
                    upsert_finisher(
                        connection, event_id=extra_event, name="Петров Пётр", gender="M", age=31,
                        bib_number="1", country="Россия", pace_seconds=300,
                        finish_time_seconds=1500, overall_place=1,
                    )
                    connection.execute(
                        "UPDATE results SET club = 'Runlab' WHERE event_id = ?", (extra_event,)
                    )
            connection.commit()
            connection.close()

            self.assertTrue(build_dashboard(source, cache, force=True))
            api = DashboardAPI(source, cache)
            club_id = api.clubs("Runlab")[0]["id"]
            events = api.club(club_id, {"from": "2025", "to": "2026"})["top_events"]
            self.assertEqual(
                [(row["label"], row["athletes"], row["starts"]) for row in events],
                [("Скорость", 4, 7)],
            )

    def test_build_tolerates_results_without_places(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            cache = root / "cache.sqlite"
            connection = connect(source)
            race_id = upsert_race(
                connection,
                slug="plain",
                title="Забег",
                city="Москва",
                start_date="2026-11-21",
                end_date=None,
                source_url="https://results.runc.run/event/plain/overview/",
            )
            event = upsert_event(
                connection, race_id=race_id, source_distance_id=1,
                title="Забег", event_date="2026-11-21", city="Москва",
                distance_km=10.0, distance_label="10 км", discipline="run",
            )
            result_id = upsert_finisher(
                connection, event_id=event, name="Иванов Иван", gender="M", age=30,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=None, overall_place=None,
            )
            connection.execute("UPDATE results SET club = 'Runlab' WHERE id = ?", (result_id,))
            connection.commit()
            connection.close()

            self.assertTrue(build_dashboard(source, cache, force=True))
            stored = sqlite3.connect(cache)
            stored.row_factory = sqlite3.Row
            roster = stored.execute(
                "SELECT podiums, best_place FROM club_roster_yearly"
            ).fetchall()
            stored.close()
            self.assertTrue(roster)
            for row in roster:
                self.assertEqual(row["podiums"], 0)
                self.assertIsNone(row["best_place"])


    def test_identity_resolution_uses_club_and_separates_same_event_namesakes(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            cache = root / "cache.sqlite"
            connection = connect(source)

            def add_event(number: int, event_date: str) -> int:
                race_id = upsert_race(
                    connection, slug=f"identity-{number}", title="Забег", city="Москва",
                    start_date=event_date, end_date=None,
                    source_url=f"https://results.runc.run/event/identity-{number}/overview/",
                )
                return upsert_event(
                    connection, race_id=race_id, source_distance_id=1,
                    title="Забег", event_date=event_date, city="Москва",
                    distance_km=10.0, distance_label="10 км", discipline="run",
                )

            def add_result(event_id: int, age: int, bib: str, club: str | None = None) -> int:
                result_id = upsert_finisher(
                    connection, event_id=event_id, name="Сергеев Дмитрий", gender="M", age=age,
                    bib_number=bib, country="Россия", pace_seconds=300,
                    finish_time_seconds=3000, overall_place=int(bib),
                )
                if club is not None:
                    connection.execute(
                        "UPDATE results SET club = ? WHERE id = ?", (club, result_id)
                    )
                return result_id

            first = add_result(add_event(1, "2024-04-01"), 42, "1")
            hse = "Беговой клуб НИУ ВШЭ"
            april = add_result(add_event(2, "2025-04-06"), 43, "1", hse)
            night = add_event(3, "2025-06-21")
            night_hse = add_result(night, 43, "1", hse)
            night_other = add_result(night, 43, "2")
            unrelated = add_result(add_event(4, "2025-07-05"), 45, "1")
            july = add_result(add_event(5, "2025-07-19"), 44, "1", hse)
            october = add_result(add_event(6, "2026-10-11"), 45, "1", hse)
            connection.commit()
            connection.close()

            self.assertTrue(build_dashboard(source, cache, force=True))
            stored = sqlite3.connect(cache)
            stored.row_factory = sqlite3.Row
            ids = {
                result_id: stored.execute(
                    "SELECT athlete_id FROM starts WHERE result_id = ?", (result_id,)
                ).fetchone()[0]
                for result_id in (first, april, night_hse, night_other, unrelated, july, october)
            }
            self.assertEqual(len({ids[key] for key in (first, april, night_hse, july, october)}), 1)
            self.assertNotEqual(ids[night_other], ids[night_hse])
            self.assertNotEqual(ids[unrelated], ids[night_hse])
            self.assertEqual(
                stored.execute(
                    "SELECT birth_year FROM athletes WHERE id = ?", (ids[night_hse],)
                ).fetchone()[0],
                1981,
            )
            club_id = stored.execute(
                "SELECT club_id FROM starts WHERE result_id = ?", (april,)
            ).fetchone()[0]
            stored.close()

            api = DashboardAPI(source, cache)
            profile = api.club(club_id, {})
            self.assertEqual(profile["summary"]["athletes"], 1)
            self.assertEqual(profile["roster"][0]["starts"], 4)

    def test_identity_resolution_uses_pace_after_club_tie(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            cache = root / "cache.sqlite"
            connection = connect(source)

            def add_event(number: int, event_date: str) -> int:
                race_id = upsert_race(
                    connection, slug=f"pace-{number}", title="Забег", city="Москва",
                    start_date=event_date, end_date=None,
                    source_url=f"https://results.runc.run/event/pace-{number}/overview/",
                )
                return upsert_event(
                    connection, race_id=race_id, source_distance_id=1,
                    title="Забег", event_date=event_date, city="Москва",
                    distance_km=10.0, distance_label="10 км", discipline="run",
                )

            def add_result(event_id: int, age: int, bib: str, pace: int) -> int:
                result_id = upsert_finisher(
                    connection, event_id=event_id, name="Иванов Иван", gender="M", age=age,
                    bib_number=bib, country="Россия", pace_seconds=pace,
                    finish_time_seconds=pace * 10, overall_place=int(bib),
                )
                connection.execute("UPDATE results SET club = 'Runlab' WHERE id = ?", (result_id,))
                return result_id

            first_event = add_event(1, "2024-01-01")
            fast = add_result(first_event, 30, "1", 300)
            slow = add_result(first_event, 30, "2", 360)
            later = add_result(add_event(2, "2025-01-01"), 31, "1", 305)
            connection.commit()
            connection.close()

            self.assertTrue(build_dashboard(source, cache, force=True))
            stored = sqlite3.connect(cache)
            ids = {
                result_id: stored.execute(
                    "SELECT athlete_id FROM starts WHERE result_id = ?", (result_id,)
                ).fetchone()[0]
                for result_id in (fast, slow, later)
            }
            stored.close()
            self.assertEqual(ids[later], ids[fast])
            self.assertNotEqual(ids[later], ids[slow])


class ServerModeTests(unittest.TestCase):
    def _request(self, server: DashboardServer, method: str, path: str, auth: str | None = None):
        thread = threading.Thread(target=server.handle_request)
        thread.start()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
        headers = {"Authorization": auth} if auth else {}
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        body = response.read()
        connection.close()
        thread.join()
        return response, body

    @staticmethod
    def _basic(user: str, password: str) -> str:
        token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
        return f"Basic {token}"

    def test_readonly_and_basic_auth(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache.sqlite"
            connection = sqlite3.connect(cache)
            connection.executescript(
                """
                CREATE TABLE clubs (id TEXT PRIMARY KEY, name TEXT NOT NULL, name_search TEXT NOT NULL);
                CREATE TABLE club_stats (
                    club_id TEXT PRIMARY KEY, starts INTEGER, athletes INTEGER,
                    first_year INTEGER, last_year INTEGER
                );
                INSERT INTO clubs VALUES ('c1', 'Runlab', 'runlab');
                INSERT INTO club_stats VALUES ('c1', 1, 1, 2026, 2026);
                """
            )
            connection.close()
            api = DashboardAPI(Path(folder) / "missing.sqlite", cache)
            auth = ("admin", "пароль")
            server = DashboardServer(("127.0.0.1", 0), Handler, api, readonly=True, auth=auth)
            self.addCleanup(server.server_close)

            response, _ = self._request(server, "GET", "/")
            self.assertEqual(response.status, 401)
            self.assertIn("Basic", response.getheader("WWW-Authenticate"))
            response, _ = self._request(server, "GET", "/", self._basic("admin", "wrong"))
            self.assertEqual(response.status, 401)

            response, _ = self._request(server, "GET", "/", self._basic("admin", "пароль"))
            self.assertEqual(response.status, 200)
            response, body = self._request(
                server, "GET", "/api/clubs?search=runlab", self._basic("admin", "пароль")
            )
            self.assertEqual(response.status, 200)
            self.assertEqual(body.decode("utf-8"), '[{"id": "c1", "name": "Runlab", "starts": 1, "athletes": 1, "first_year": 2026, "last_year": 2026}]')

            response, body = self._request(server, "POST", "/api/refresh", self._basic("admin", "пароль"))
            self.assertEqual(response.status, 403)
            self.assertIn("отключено", body.decode("utf-8"))

    def test_open_mode_without_auth(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache.sqlite"
            sqlite3.connect(cache).close()
            api = DashboardAPI(Path(folder) / "missing.sqlite", cache)
            server = DashboardServer(("127.0.0.1", 0), Handler, api)
            self.addCleanup(server.server_close)

            response, _ = self._request(server, "GET", "/")
            self.assertEqual(response.status, 200)


if __name__ == "__main__":
    unittest.main()
