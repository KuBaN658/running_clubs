"""Display helpers for paces and finish times stored in seconds."""

from __future__ import annotations


def median(values: list[int]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def format_pace(seconds: float | None) -> str | None:
    if seconds is None or seconds <= 0:
        return None
    total = int(round(seconds))
    minutes, secs = divmod(total, 60)
    return f"{minutes}:{secs:02d}"


def format_clock(seconds: int | None, *, pad_hours: bool = False) -> str | None:
    if seconds is None or seconds < 0:
        return None
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if pad_hours or hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def gender_label(gender: str | None, *, plural: bool = False) -> str | None:
    if gender == "M":
        return "Мужчины" if plural else "Мужчина"
    if gender == "F":
        return "Женщины" if plural else "Женщина"
    return None
