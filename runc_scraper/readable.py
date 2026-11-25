"""Читаемая копия CSV-витрины results_flat.

Убирает id. Финиш пишет как часы:минуты:секунды (0:29:21), темп — как минуты:секунды
на километр (2:57). Остальные поля копируются как есть.
"""

from __future__ import annotations

import argparse
import csv
from collections.abc import Mapping, Sequence
from pathlib import Path

from runc_scraper.mart import COLUMNS
from runc_scraper.format import format_clock, format_pace

_RENAME = {
    "finish_time_seconds": "finish_time",
    "pace_seconds": "pace",
}

READABLE_COLUMNS = tuple(_RENAME.get(name, name) for name in COLUMNS if name != "id")


def parse_seconds(value: str) -> int | None:
    text = value.strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return None
    return int(round(float(text)))


def readable_row(row: Mapping[str, str]) -> list[str]:
    values: list[str] = []
    for name in COLUMNS:
        if name == "id":
            continue
        if name == "finish_time_seconds":
            values.append(_text(format_clock(parse_seconds(row.get(name, "")), pad_hours=True)))
        elif name == "pace_seconds":
            values.append(_text(format_pace(parse_seconds(row.get(name, "")))))
        else:
            values.append(row.get(name, ""))
    return values


def write_readable_csv(source: Path, destination: Path) -> int:
    source = Path(source)
    destination = Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError("Исходный и выходной файл должны быть разными")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open(newline="", encoding="utf-8") as src:
        reader = csv.DictReader(src)
        _check_header(reader.fieldnames)
        with destination.open("w", newline="", encoding="utf-8") as dst:
            writer = csv.writer(dst)
            writer.writerow(READABLE_COLUMNS)
            written = 0
            for row in reader:
                writer.writerow(readable_row(row))
                written += 1
    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Сделать человекочитаемую копию results_flat.csv"
    )
    parser.add_argument(
        "--csv",
        default="data/results_flat.csv",
        help="Исходная витрина, например data/results_flat.csv",
    )
    parser.add_argument(
        "--out",
        default="data/results_readable.csv",
        help="Куда записать читаемую таблицу",
    )
    args = parser.parse_args()
    written = write_readable_csv(Path(args.csv), Path(args.out))
    print(f"readable: {args.out} ({written} строк)")


def _text(value: str | None) -> str:
    return "" if value is None else value


def _check_header(fieldnames: Sequence[str] | None) -> None:
    present = set(fieldnames or [])
    missing = [name for name in COLUMNS if name != "id" and name not in present]
    if missing:
        raise ValueError("В CSV нет колонок: " + ", ".join(missing))


if __name__ == "__main__":
    main()
