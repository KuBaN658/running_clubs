import csv
import tempfile
import unittest
from pathlib import Path

from runc_scraper.readable import READABLE_COLUMNS, readable_row, write_readable_csv

HEADER = (
    "id,event_id,name,gender,age,bib_number,club,finish_time_seconds,pace_seconds,"
    "overall_place,gender_place,age_group_place,event_name,event_date,distance_km\n"
)


class ReadableTests(unittest.TestCase):
    def test_columns_drop_id_and_rename_times(self) -> None:
        self.assertNotIn("id", READABLE_COLUMNS)
        self.assertNotIn("finish_time_seconds", READABLE_COLUMNS)
        self.assertNotIn("pace_seconds", READABLE_COLUMNS)
        self.assertEqual(
            READABLE_COLUMNS,
            (
                "event_id",
                "name",
                "gender",
                "age",
                "bib_number",
                "club",
                "finish_time",
                "pace",
                "overall_place",
                "gender_place",
                "age_group_place",
                "event_name",
                "event_date",
                "distance_km",
            ),
        )

    def test_row_formats_times_and_keeps_the_rest(self) -> None:
        row = {
            "id": "1",
            "event_id": "1",
            "name": "Ахмадеев Ринас",
            "gender": "M",
            "age": "37",
            "bib_number": "268",
            "club": "CloudG",
            "finish_time_seconds": "1761",
            "pace_seconds": "177",
            "overall_place": "1",
            "gender_place": "1",
            "age_group_place": "",
            "event_name": "БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА 10 км",
            "event_date": "2026-08-23",
            "distance_km": "10.0",
        }
        self.assertEqual(
            readable_row(row),
            [
                "1",
                "Ахмадеев Ринас",
                "M",
                "37",
                "268",
                "CloudG",
                "0:29:21",
                "2:57",
                "1",
                "1",
                "",
                "БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА 10 км",
                "2026-08-23",
                "10.0",
            ],
        )

    def test_csv_writes_empty_times_and_long_finishes(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "results_flat.csv"
            source.write_text(
                HEADER
                + "1,2,Самар Максим,M,37,2211,,4633,309,2214,,1962,Садовое кольцо 15 км,2026-05-16,15.0\n"
                + '2,2,"Иванов, Иван",F,29,10,Клуб,,,,,,Старт,2026-05-16,15.0\n',
                encoding="utf-8",
            )
            target = root / "out" / "results_readable.csv"
            written = write_readable_csv(source, target)
            self.assertEqual(written, 2)
            with target.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0], list(READABLE_COLUMNS))
            by_name = dict(zip(READABLE_COLUMNS, rows[1], strict=True))
            self.assertEqual(by_name["name"], "Самар Максим")
            self.assertEqual(by_name["club"], "")
            self.assertEqual(by_name["finish_time"], "1:17:13")
            self.assertEqual(by_name["pace"], "5:09")
            self.assertEqual(by_name["gender_place"], "")
            self.assertEqual(by_name["age_group_place"], "1962")
            blank = dict(zip(READABLE_COLUMNS, rows[2], strict=True))
            self.assertEqual(blank["name"], "Иванов, Иван")
            self.assertEqual(blank["finish_time"], "")
            self.assertEqual(blank["pace"], "")

    def test_missing_column_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "partial.csv"
            source.write_text("name,finish_time_seconds\nАнна,100\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                write_readable_csv(source, root / "out.csv")

    def test_same_path_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "results_flat.csv"
            path.write_text(HEADER, encoding="utf-8")
            with self.assertRaises(ValueError):
                write_readable_csv(path, path)


if __name__ == "__main__":
    unittest.main()
