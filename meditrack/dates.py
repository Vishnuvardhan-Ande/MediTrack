"""Date parsing and status calculations that preserve month-only precision."""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timezone

MONTHS = {
    name.lower(): number
    for number, names in enumerate(
        [
            (),
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for name in names
}


def _year(value: str) -> int:
    year = int(value)
    if len(value) == 2:
        return 2000 + year if year <= 79 else 1900 + year
    return year


def _valid_month_year(year: int, month: int) -> str | None:
    if 1900 <= year <= 2199 and 1 <= month <= 12:
        return f"{year:04d}-{month:02d}"
    return None


def normalize_date(value: str | None) -> str | None:
    """Return YYYY-MM or YYYY-MM-DD; ambiguous numeric day/month is rejected."""
    if value is None or not value.strip():
        return None
    text = re.sub(r"\s+", " ", value.strip()).upper()
    text = text.replace(",", " ")

    match = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
        except ValueError:
            return None

    match = re.fullmatch(r"(\d{1,2})[- /]([A-Z]{3,9})[- /](\d{2,4})", text)
    if match:
        month = MONTHS.get(match.group(2).lower())
        if not month:
            month = next((number for name, number in MONTHS.items() if name.startswith(match.group(2).lower()[:3])), None)
        if month:
            try:
                return date(_year(match.group(3)), month, int(match.group(1))).isoformat()
            except ValueError:
                return None

    match = re.fullmatch(r"([A-Z]{3,9})[- /](\d{2,4})", text)
    if match:
        name = match.group(1).lower()
        month = MONTHS.get(name) or next((n for m, n in MONTHS.items() if m.startswith(name[:3])), None)
        return _valid_month_year(_year(match.group(2)), month) if month else None

    match = re.fullmatch(r"(\d{4})[-/.](\d{1,2})", text)
    if match:
        return _valid_month_year(int(match.group(1)), int(match.group(2)))

    match = re.fullmatch(r"(\d{1,2})[-/.](\d{2,4})", text)
    if match:
        return _valid_month_year(_year(match.group(2)), int(match.group(1)))

    match = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", text)
    if match:
        first, second, year = int(match.group(1)), int(match.group(2)), _year(match.group(3))
        if first > 12 >= second:
            day, month = first, second
        elif second > 12 >= first:
            month, day = first, second
        else:
            return None
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None

    return None


def normalize_user_date(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    normalized = normalize_date(value)
    if not normalized:
        raise ValueError("Use YYYY-MM, YYYY-MM-DD, MM/YYYY, MM/YY, or an unambiguous printed date such as 18-Mar-2027.")
    return normalized


def date_for_expiry(value: str) -> date | None:
    normalized = normalize_date(value)
    if not normalized:
        return None
    if len(normalized) == 7:
        year, month = map(int, normalized.split("-"))
        return date(year, month, calendar.monthrange(year, month)[1])
    return date.fromisoformat(normalized)


def expiry_status(value: str | None, today: date | None = None) -> str:
    expiry = date_for_expiry(value or "")
    if expiry is None:
        return "unknown"
    today = today or datetime.now(timezone.utc).date()
    days_remaining = (expiry - today).days
    if days_remaining < 0:
        return "expired"
    if days_remaining <= 30:
        return "expiring"
    return "safe"
