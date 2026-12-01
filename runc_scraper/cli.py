"""Command line entry point."""

from __future__ import annotations

import argparse
from pathlib import Path

from dashboard.build import DEFAULT_CACHE, build_dashboard
from runc_scraper.db import connect
from runc_scraper.http import Client
from runc_scraper.scrape import scrape


def main() -> None:
    parser = argparse.ArgumentParser(description="Собрать публичные результаты results.runc.run")
    parser.add_argument("--event", help="Slug одного старта, например big_run_fest_2026")
    parser.add_argument("--db", default="data/runc.sqlite", help="Путь к файлу SQLite")
    parser.add_argument("--delay", type=float, default=0.01, help="Пауза между запросами, секунды")
    parser.add_argument(
        "--refresh-days",
        type=int,
        default=14,
        help="Заново читать дистанции не старше этого числа дней",
    )
    parser.add_argument("--page-size", type=int, default=1000, help="Размер страницы протокола, до 1000")
    parser.add_argument("--max-pages", type=int, help="Остановиться после N страниц протокола на дистанцию")
    parser.add_argument("--max-details", type=int, help="Скачать не больше N карточек на дистанцию")
    args = parser.parse_args()
    conn = connect(Path(args.db))
    try:
        with Client(delay=args.delay) as client:
            scrape(
                conn,
                client,
                event_slug=args.event,
                refresh_days=args.refresh_days,
                page_size=args.page_size,
                max_pages=args.max_pages,
                max_details=args.max_details,
            )
    finally:
        conn.close()
    build_dashboard(Path(args.db), DEFAULT_CACHE)


if __name__ == "__main__":
    main()
