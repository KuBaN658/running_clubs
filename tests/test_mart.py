import csv
import tempfile
import unittest
from pathlib import Path

from runc_scraper.db import apply_details, connect, upsert_event, upsert_finisher, upsert_race
from runc_scraper.mart import COLUMNS, refresh_results_flat, write_csv


class MartTests(unittest.TestCase):
    def test_view_joins_finisher_and_distance(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            conn = connect(Path(folder) / "runc.sqlite")
            race_id = upsert_race(
                conn,
                slug="sadovoe",
                title="Садовое кольцо",
                city="Москва",
                start_date="2026-05-16",
                end_date=None,
                source_url="https://results.runc.run/event/sadovoe/overview/",
            )
            first_event = upsert_event(
                conn,
                race_id=race_id,
                source_distance_id=1,
                title="Садовое кольцо",
                event_date="2026-05-16",
                city="Москва",
                distance_km=15,
                distance_label="15 км",
                discipline="run",
            )
            second_event = upsert_event(
                conn,
                race_id=race_id,
                source_distance_id=2,
                title="Садовое кольцо 15 км",
                event_date="2026-05-16",
                city="Москва",
                distance_km=15,
                distance_label="15 км",
                discipline="run",
            )
            first_id = upsert_finisher(
                conn,
                event_id=first_event,
                name="Самар Максим",
                gender="M",
                age=37,
                bib_number="2211",
                country=None,
                pace_seconds=309,
                finish_time_seconds=4633,
                overall_place=2214,
            )
            apply_details(
                conn,
                first_id,
                name=None,
                gender=None,
                age=None,
                country=None,
                club=None,
                age_group="M35",
                finish_time_seconds=None,
                gun_time_seconds=None,
                pace_seconds=None,
                overall_place=None,
                overall_total=None,
                gender_place=1962,
                gender_total=None,
                age_group_place=None,
                age_group_total=None,
                gun_place=None,
                gun_total=None,
                splits=[],
            )
            upsert_finisher(
                conn,
                event_id=second_event,
                name="Мячин Роман",
                gender="M",
                age=39,
                bib_number="2070",
                country=None,
                pace_seconds=309,
                finish_time_seconds=4634,
                overall_place=2215,
            )
            conn.commit()

            count = refresh_results_flat(conn)
            self.assertEqual(count, 2)
            columns = [
                row["name"]
                for row in conn.execute("PRAGMA table_info(results_flat)").fetchall()
            ]
            self.assertEqual(columns, list(COLUMNS))
            self.assertNotIn("age_group", columns)

            rows = conn.execute(
                "SELECT * FROM results_flat ORDER BY id"
            ).fetchall()
            self.assertEqual(rows[0]["name"], "Самар Максим")
            self.assertEqual(rows[0]["event_name"], "Садовое кольцо 15 км")
            self.assertEqual(rows[0]["event_date"], "2026-05-16")
            self.assertEqual(rows[0]["distance_km"], 15)
            self.assertEqual(rows[0]["gender_place"], 1962)
            self.assertIsNone(rows[0]["club"])
            self.assertIsNone(rows[0]["age_group_place"])
            self.assertEqual(rows[1]["event_name"], "Садовое кольцо 15 км")
            self.assertEqual(rows[1]["bib_number"], "2070")

            again = refresh_results_flat(conn)
            self.assertEqual(again, 2)
            conn.close()

    def test_csv_uses_empty_fields_for_nulls(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            conn = connect(root / "runc.sqlite")
            race_id = upsert_race(
                conn,
                slug="sadovoe",
                title="Садовое кольцо",
                city=None,
                start_date="2026-05-16",
                end_date=None,
                source_url="https://results.runc.run/event/sadovoe/overview/",
            )
            event_id = upsert_event(
                conn,
                race_id=race_id,
                source_distance_id=1,
                title="Садовое кольцо",
                event_date="2026-05-16",
                city=None,
                distance_km=15,
                distance_label="15 км",
                discipline="run",
            )
            upsert_finisher(
                conn,
                event_id=event_id,
                name="Самар Максим",
                gender="M",
                age=37,
                bib_number="2211",
                country=None,
                pace_seconds=309,
                finish_time_seconds=4633,
                overall_place=2214,
            )
            conn.commit()
            refresh_results_flat(conn)
            target = root / "out" / "results_flat.csv"
            written = write_csv(conn, target)
            self.assertEqual(written, 1)
            with target.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0], list(COLUMNS))
            by_name = dict(zip(COLUMNS, rows[1], strict=True))
            self.assertEqual(by_name["name"], "Самар Максим")
            self.assertEqual(by_name["club"], "")
            self.assertEqual(by_name["gender_place"], "")
            self.assertEqual(by_name["event_name"], "Садовое кольцо 15 км")
            self.assertEqual(by_name["finish_time_seconds"], "4633")
            self.assertEqual(by_name["distance_km"], "15.0")
            conn.close()


if __name__ == "__main__":
    unittest.main()
