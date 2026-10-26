"""Incremental scrape of public results.runc.run pages."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from runc_scraper.db import (
    apply_details,
    event_row,
    mark_details_missing,
    mark_event_parsed,
    pending_details,
    set_participants_count,
    upsert_event,
    upsert_finisher,
    upsert_race,
)
from runc_scraper.http import Client, NotFound
from runc_scraper.parse import (
    BASE_URL,
    RaceSummary,
    finishers_page_url,
    overview_url,
    parse_athlete_card,
    parse_event_page,
    parse_finishers_page,
    parse_race_list,
    result_page_url,
)

# Протокол этой эстафеты стабильно отвечает HTTP 500 и обрывает обход.
SKIP_SLUGS = frozenset({"mm_stud_relay_24"})


def scrape(
    conn: sqlite3.Connection,
    client: Client,
    *,
    event_slug: str | None = None,
    refresh_days: int = 14,
    page_size: int = 1000,
    max_pages: int | None = None,
    max_details: int | None = None,
) -> None:
    page_size = min(page_size, 1000)
    for race in _races(client, event_slug):
        if race.slug in SKIP_SLUGS:
            print(f"{race.slug}: страница отвечает ошибкой, пропуск")
            continue
        try:
            overview_html = client.get_text(race.source_url or overview_url(race.slug))
        except NotFound:
            print(f"{race.slug}: страница старта не найдена, пропуск")
            continue
        header = parse_event_page(overview_html, fallback_label=race.distance_label)
        race_id = upsert_race(
            conn,
            slug=race.slug,
            title=header.title or race.title,
            city=header.city or race.city,
            start_date=header.event_date or race.start_date,
            end_date=header.end_date or race.end_date,
            source_url=race.source_url,
        )
        conn.commit()
        if not header.distances:
            print(f"{race.slug}: дистанции не найдены, пропуск")
            continue
        for distance in header.distances:
            event_id = upsert_event(
                conn,
                race_id=race_id,
                source_distance_id=distance.source_distance_id,
                title=header.title or race.title,
                event_date=header.event_date or race.start_date,
                city=header.city or race.city,
                distance_km=distance.distance_km,
                distance_label=distance.distance_label,
                discipline=distance.discipline,
            )
            conn.commit()
            stored = event_row(conn, event_id)
            recent = _is_recent(stored["event_date"], refresh_days)
            if stored["parsed_at"] and not recent:
                print(f"{race.slug}: {distance.distance_label} уже собрана")
                continue
            lists_done = _scrape_finishers(
                conn,
                client,
                slug=race.slug,
                event_id=event_id,
                distance_id=distance.source_distance_id,
                distance_label=distance.distance_label,
                page_size=page_size,
                max_pages=max_pages,
            )
            details_done = _scrape_details(
                conn,
                client,
                slug=race.slug,
                event_id=event_id,
                distance_label=distance.distance_label,
                distance_km=distance.distance_km,
                refresh=bool(stored["parsed_at"] and recent),
                max_details=max_details,
            )
            if lists_done and details_done:
                mark_event_parsed(conn, event_id)
                conn.commit()
                print(f"{race.slug}: {distance.distance_label} собрана")


def _races(client: Client, event_slug: str | None) -> list[RaceSummary]:
    races = parse_race_list(client.get_text(f"{BASE_URL}/races/"))
    if event_slug is None:
        return races
    selected = [race for race in races if race.slug == event_slug]
    if selected:
        return selected
    return [
        RaceSummary(
            slug=event_slug,
            title=event_slug,
            city=None,
            start_date=None,
            end_date=None,
            source_url=overview_url(event_slug),
            distance_label=None,
        )
    ]


def _is_recent(event_date: str | None, refresh_days: int) -> bool:
    if not event_date:
        return False
    return date.fromisoformat(event_date) >= date.today() - timedelta(days=refresh_days)


def _scrape_finishers(
    conn: sqlite3.Connection,
    client: Client,
    *,
    slug: str,
    event_id: int,
    distance_id: int,
    distance_label: str,
    page_size: int,
    max_pages: int | None,
) -> bool:
    page = 1
    while True:
        url = finishers_page_url(slug, distance_id, page, page_size)
        try:
            parsed = parse_finishers_page(client.get_text(url))
        except NotFound:
            print(f"{slug}: {distance_label}, страница {page} не найдена")
            return False
        if page == 1:
            set_participants_count(conn, event_id, parsed.participants_count)
        for row in parsed.rows:
            upsert_finisher(
                conn,
                event_id=event_id,
                name=row.name,
                gender=row.gender,
                age=row.age,
                bib_number=row.bib_number,
                country=row.country,
                pace_seconds=row.pace_seconds,
                finish_time_seconds=row.finish_time_seconds,
                overall_place=row.overall_place,
            )
        conn.commit()
        print(
            f"{slug}: {distance_label}, страница {page}/{parsed.page_count}, "
            f"строк {len(parsed.rows)}"
        )
        if page >= parsed.page_count:
            return True
        if max_pages is not None and page >= max_pages:
            return False
        page += 1


def _scrape_details(
    conn: sqlite3.Connection,
    client: Client,
    *,
    slug: str,
    event_id: int,
    distance_label: str,
    distance_km: float | None,
    refresh: bool,
    max_details: int | None,
) -> bool:
    pending = pending_details(conn, event_id, refresh=refresh)
    if max_details is not None:
        batch = pending[:max_details]
        truncated = len(pending) > max_details
    else:
        batch = pending
        truncated = False
    total = len(batch)
    for index, row in enumerate(batch, start=1):
        url = result_page_url(slug, row["bib_number"])
        try:
            card = parse_athlete_card(client.get_text(url), distance_km=distance_km)
        except NotFound:
            mark_details_missing(conn, row["id"])
            conn.commit()
            print(f"{slug}: карточка {row['bib_number']} не найдена")
            continue
        apply_details(
            conn,
            row["id"],
            name=card.name,
            gender=card.gender,
            age=card.age,
            country=card.country,
            club=card.club,
            age_group=card.age_group,
            finish_time_seconds=card.finish_time_seconds,
            gun_time_seconds=card.gun_time_seconds,
            pace_seconds=card.pace_seconds,
            overall_place=card.overall_place,
            overall_total=card.overall_total,
            gender_place=card.gender_place,
            gender_total=card.gender_total,
            age_group_place=card.age_group_place,
            age_group_total=card.age_group_total,
            gun_place=card.gun_place,
            gun_total=card.gun_total,
            splits=[
                {
                    "checkpoint": split.checkpoint,
                    "checkpoint_order": order,
                    "time_seconds": split.time_seconds,
                    "pace_seconds": split.pace_seconds,
                    "overall_place": split.overall_place,
                    "gender_place": split.gender_place,
                    "age_group_place": split.age_group_place,
                }
                for order, split in enumerate(card.splits, start=1)
            ],
        )
        conn.commit()
        if index == 1 or index == total or index % 50 == 0:
            print(f"{slug}: {distance_label}, карточка {index}/{total}")
    return not truncated
