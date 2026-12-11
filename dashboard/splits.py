from __future__ import annotations

import re
from math import isclose

from dashboard.normalize import fold, parse_distance

_LATIN_DISTANCE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(km|k|m)\b")
_FINISH_LABELS = {"финиш", "finish", "full course"}


def _checkpoint_distance(label: str) -> float | None:
    if label == "half marathon":
        return 21.0975
    return parse_distance(_LATIN_DISTANCE.sub(
        lambda match: f"{match[1]} {'м' if match[2] == 'm' else 'км'}", label
    ))


def race_segments(
    rows: list[dict],
    distance_km: float | None,
    finish_time_seconds: int | None,
    overall_place: int | None,
) -> list[dict]:
    points: list[tuple[float, int, int | None]] = []
    finish_point: tuple[int, int | None] | None = None
    previous_km, previous_time = 0.0, 0
    for row in rows:
        label = fold(row["checkpoint"])
        time = row["time_seconds"]
        if not time or time <= previous_time:
            continue
        km = _checkpoint_distance(label)
        if distance_km is not None and (
            label in _FINISH_LABELS
            or (km is not None and isclose(
                km, distance_km, abs_tol=0.0051 if distance_km >= 1 else 0
            ))
        ):
            finish_point = (time, row["overall_place"] or overall_place)
            break
        if km is None or km <= previous_km:
            continue
        if distance_km is not None and km > distance_km:
            continue
        points.append((km, time, row["overall_place"]))
        previous_km, previous_time = km, time

    finish_time, finish_place = finish_point or (finish_time_seconds, overall_place)
    if distance_km and (points or finish_point) and finish_time and finish_time > previous_time:
        points.append((distance_km, finish_time, finish_place))

    segments = []
    previous_km, previous_time = 0.0, 0
    for km, time, place in points:
        elapsed = time - previous_time
        segments.append({
            "start_km": previous_km,
            "end_km": km,
            "time_seconds": elapsed,
            "pace_seconds": elapsed / (km - previous_km),
            "overall_place": place,
        })
        previous_km, previous_time = km, time
    return segments
