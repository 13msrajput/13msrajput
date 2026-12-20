#!/usr/bin/env python3
"""Generate a 3D isometric GitHub contribution graph as a self-contained SVG.

Data source
-----------
The public, unauthenticated HTML fragment that github.com itself uses to draw
the contribution calendar on a profile page::

    https://github.com/users/<username>/contributions

This is NOT a documented, supported API.  GitHub can change its markup or
rate limits at any time.  The generator therefore validates the structure of
every response, cross-checks the daily counts against the total GitHub prints
in the page heading, and refuses to write anything when validation fails, so a
previously generated valid SVG is never replaced by bad data.

No token, no third-party service and no non-stdlib dependency is used.

Visibility
----------
The calendar only contains what a signed-out visitor sees.  Private
contributions appear only if the account has "Include private contributions on
my profile" enabled, and then only as anonymous counts.

Usage
-----
    python scripts/generate_contributions.py --user 13msrajput
    python scripts/generate_contributions.py --validate assets/contributions-3d.svg
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import html.parser
import http.client
import json
import logging
import math
import os
import re
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Final
from xml.sax.saxutils import escape as _xml_escape

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

LOGGER: Final = logging.getLogger("contribution_graph")

GITHUB_HOST: Final = "github.com"
CONTRIBUTIONS_URL: Final = "https://github.com/users/{user}/contributions"
USER_AGENT: Final = "contribution-graph-generator/1.0 (+https://github.com/{user}/{user})"

# GitHub user names: alphanumerics and single hyphens, no leading or trailing
# hyphen, at most 39 characters.  Strict validation also keeps the name safe to
# embed in a URL and in SVG text.
USERNAME_RE: Final = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")

DEFAULT_TIMEOUT: Final = 15.0
DEFAULT_MAX_ATTEMPTS: Final = 4
DEFAULT_BASE_DELAY: Final = 2.0
DEFAULT_MAX_DELAY: Final = 30.0
RETRYABLE_STATUS: Final = frozenset({408, 425, 429, 500, 502, 503, 504})

MAX_RESPONSE_BYTES: Final = 2 * 1024 * 1024
MAX_CELLS: Final = 400  # a one-year window has 365 or 366 days
MAX_SPAN_DAYS: Final = 400
MAX_DAILY_COUNT: Final = 1_000_000  # sanity bound, far above any real day
MAX_SVG_CHARS: Final = 1_000_000

MONTHS: Final = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Palette (GitHub dark theme, emerald accents).
COLOR_BG: Final = "#0D1117"
COLOR_CARD: Final = "#161B22"
COLOR_GREEN: Final = "#3FB950"
COLOR_HIGHLIGHT: Final = "#56D364"
COLOR_TEXT: Final = "#E6EDF3"
COLOR_MUTED: Final = "#8B949E"
COLOR_BORDER: Final = "#30363D"
LEVEL_COLORS: Final = ("#161B22", "#0E4429", "#006D32", "#26A641", "#39D353")
FONT_STACK: Final = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"

# Canvas and layout (SVG user units).
CANVAS_W: Final = 1000
CANVAS_H: Final = 548
PANEL_X: Final = 20
PANEL_Y: Final = 20
PANEL_W: Final = 716
PANEL_H: Final = 480
STATS_X: Final = 752
STATS_W: Final = 228
CARD_H: Final = 88
CARD_GAP: Final = 10
FOOTER_Y: Final = 526
PANEL_PAD: Final = 18

COS30: Final = math.sqrt(3) / 2
SIN30: Final = 0.5
MAX_HEIGHT_RATIO: Final = 3.8  # tallest block, in tile edge lengths
MIN_HEIGHT_RATIO: Final = 0.3  # shortest non-empty block
TILE_INSET: Final = 0.07  # gap between neighbouring blocks, in tile units
LEFT_SHADE: Final = 0.78
RIGHT_SHADE: Final = 0.58
GLYPH_WIDTH_EM: Final = 0.62  # conservative average glyph width used for fit checks

TIMESTAMP_RE: Final = re.compile(r'(<text id="updated-at"[^>]*>)[^<]*(</text>)')


# --------------------------------------------------------------------------- #
# Errors and logging
# --------------------------------------------------------------------------- #


class ContributionError(Exception):
    """Base class for every expected failure."""


class FetchError(ContributionError):
    """The contribution page could not be retrieved."""


class DataValidationError(ContributionError):
    """The retrieved data is malformed, incomplete or inconsistent."""


class SvgValidationError(ContributionError):
    """The generated SVG failed the safety or structure checks."""


class _RetryableError(Exception):
    """Internal signal: this attempt failed but may succeed if repeated."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _field(value: object) -> str:
    text = str(value)
    if text and all(ch.isalnum() or ch in "-_./:=@+," for ch in text):
        return text
    return json.dumps(text, ensure_ascii=True)


def log_event(level: int, event: str, **fields: object) -> None:
    """Emit one structured ``key=value`` log line."""
    parts = [f"event={event}"] + [f"{key}={_field(val)}" for key, val in fields.items()]
    LOGGER.log(level, " ".join(parts))


def configure_logging(verbose: bool) -> None:
    """Send UTC-timestamped structured logs to stderr."""
    formatter = logging.Formatter("%(asctime)s level=%(levelname)s %(message)s", "%Y-%m-%dT%H:%M:%SZ")
    formatter.converter = time.gmtime
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(formatter)
    LOGGER.handlers[:] = [handler]
    LOGGER.setLevel(logging.DEBUG if verbose else logging.INFO)
    LOGGER.propagate = False


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #


@dataclasses.dataclass(frozen=True, slots=True)
class ParsedDay:
    """A day exactly as parsed; ``level`` is None when the source had none."""

    date: dt.date
    count: int
    level: int | None


@dataclasses.dataclass(frozen=True, slots=True)
class ParsedPage:
    days: tuple[ParsedDay, ...]
    reported_total: int | None


@dataclasses.dataclass(frozen=True, slots=True)
class ContributionDay:
    date: dt.date
    count: int
    level: int


@dataclasses.dataclass(frozen=True, slots=True)
class ContributionCalendar:
    """Dense, sorted, gap-free sequence of days."""

    days: tuple[ContributionDay, ...]
    missing_dates: int


@dataclasses.dataclass(frozen=True, slots=True)
class Streak:
    length: int
    start: dt.date | None
    end: dt.date | None


EMPTY_STREAK: Final = Streak(0, None, None)


@dataclasses.dataclass(frozen=True, slots=True)
class Stats:
    total: int
    day_count: int
    average_hundredths: int  # average per day * 100, rounded half up
    best_day: ContributionDay | None
    current_streak: Streak
    longest_streak: Streak
    first_date: dt.date | None
    last_date: dt.date | None
    max_count: int


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #

_ISO_DATE_RE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_username(user: str) -> str:
    """Return ``user`` if it is a syntactically valid GitHub login."""
    if not isinstance(user, str) or not USERNAME_RE.fullmatch(user):
        raise ValueError(f"invalid GitHub username: {str(user)[:60]!r}")
    return user


def parse_iso_date(text: object) -> dt.date:
    """Parse a strict ``YYYY-MM-DD`` date."""
    if not isinstance(text, str) or not _ISO_DATE_RE.fullmatch(text):
        raise DataValidationError(f"invalid date value: {str(text)[:40]!r}")
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise DataValidationError(f"invalid calendar date: {text!r}") from exc


def one_year_window(today: dt.date) -> tuple[dt.date, dt.date]:
    """Return GitHub's "last year" window ending on ``today`` (inclusive).

    The window starts the day after ``today``'s anniversary one year earlier,
    so it holds 365 days, or 366 when it contains a 29 February.  A 29 February
    ``today`` uses 28 February as the previous year's anniversary.
    """
    try:
        anniversary = today.replace(year=today.year - 1)
    except ValueError:
        anniversary = today.replace(year=today.year - 1, day=28)
    return anniversary + dt.timedelta(days=1), today


def level_for_count(count: int, max_count: int) -> int:
    """Quartile level (0-4) used only when the source gives no level."""
    if count <= 0 or max_count <= 0:
        return 0
    return min(4, max(1, -(-count * 4 // max_count)))


# --------------------------------------------------------------------------- #
# Retrieval
# --------------------------------------------------------------------------- #


def _parse_retry_after(headers: Any) -> float | None:
    raw = headers.get("Retry-After") if headers is not None else None
    if raw is None:
        return None
    try:
        seconds = float(str(raw).strip())
    except ValueError:
        return None
    return seconds if 0 <= seconds < 86_400 else None


def _fetch_once(url: str, user: str, opener: Callable[..., Any], timeout: float) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT.format(user=user),
            "Accept": "text/html",
            "Accept-Language": "en-US,en;q=0.8",
        },
        method="GET",
    )
    try:
        with opener(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            final_url = response.geturl() if hasattr(response, "geturl") else url
            if urllib.parse.urlsplit(final_url).hostname != GITHUB_HOST:
                raise FetchError(f"redirected away from {GITHUB_HOST}: {final_url[:80]!r}")
            if status is not None and status != 200:
                raise FetchError(f"unexpected HTTP status {status}")
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in RETRYABLE_STATUS:
            raise _RetryableError(f"HTTP {exc.code}", _parse_retry_after(exc.headers)) from exc
        raise FetchError(f"HTTP {exc.code} from {GITHUB_HOST}") from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, http.client.HTTPException, OSError) as exc:
        raise _RetryableError(f"network error: {type(exc).__name__}: {exc}") from exc
    if len(body) > MAX_RESPONSE_BYTES:
        raise FetchError(f"response larger than {MAX_RESPONSE_BYTES} bytes")
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DataValidationError("response is not valid UTF-8") from exc


def fetch_contribution_html(
    user: str,
    *,
    opener: Callable[..., Any] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    timeout: float = DEFAULT_TIMEOUT,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
) -> str:
    """Download the last-year calendar fragment with bounded retries.

    Waits ``base_delay * 2**n`` seconds between attempts (capped at
    ``max_delay``) and honours ``Retry-After`` within the same cap.  Only
    transient failures are retried; a 404 or other client error fails at once.
    """
    validate_username(user)
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    url = CONTRIBUTIONS_URL.format(user=urllib.parse.quote(user, safe=""))
    open_url = opener or urllib.request.urlopen
    last_error: _RetryableError | None = None
    for attempt in range(1, max_attempts + 1):
        log_event(logging.INFO, "fetch_attempt", attempt=attempt, of=max_attempts, url=url)
        try:
            markup = _fetch_once(url, user, open_url, timeout)
        except _RetryableError as exc:
            last_error = exc
            if attempt == max_attempts:
                break
            delay = min(max_delay, base_delay * 2 ** (attempt - 1))
            if exc.retry_after is not None:
                delay = min(max_delay, max(delay, exc.retry_after))
            log_event(logging.WARNING, "fetch_retry", attempt=attempt, reason=str(exc), wait_seconds=delay)
            sleep(delay)
            continue
        log_event(logging.INFO, "fetch_ok", bytes=len(markup))
        return markup
    raise FetchError(f"giving up after {max_attempts} attempts: {last_error}")


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #

_TOOLTIP_COUNT_RE: Final = re.compile(r"^(No|\d{1,3}(?:,\d{3})+|\d+) contributions? on ")
_HEADING_TOTAL_RE: Final = re.compile(r"^(\d{1,3}(?:,\d{3})*|\d+) contributions? in the last year$")


class _CalendarHTMLParser(html.parser.HTMLParser):
    """Collect calendar cells, their tooltips and the page heading."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cells: list[dict[str, str | None]] = []
        self.tooltips: dict[str, str] = {}
        self.heading = ""
        self._tip_for: str | None = None
        self._tip_buf: list[str] = []
        self._in_h2 = False
        self._h2_done = False
        self._h2_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "td" and "data-date" in attributes:
            self.cells.append(
                {"id": attributes.get("id"), "date": attributes.get("data-date"), "level": attributes.get("data-level")}
            )
        elif tag == "tool-tip":
            self._tip_for = attributes.get("for")
            self._tip_buf = []
        elif tag == "h2" and not self._h2_done:
            self._in_h2 = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "tool-tip" and self._tip_for is not None:
            self.tooltips.setdefault(self._tip_for, " ".join("".join(self._tip_buf).split()))
            self._tip_for = None
        elif tag == "h2" and self._in_h2:
            self._in_h2 = False
            self._h2_done = True
            self.heading = " ".join("".join(self._h2_buf).split())

    def handle_data(self, data: str) -> None:
        if self._tip_for is not None:
            self._tip_buf.append(data)
        if self._in_h2:
            self._h2_buf.append(data)


def _count_from_tooltip(text: str) -> int:
    match = _TOOLTIP_COUNT_RE.match(text)
    if match is None:
        raise DataValidationError(f"unrecognised tooltip text: {text[:60]!r}")
    token = match.group(1)
    count = 0 if token == "No" else int(token.replace(",", ""))
    if count > MAX_DAILY_COUNT:
        raise DataValidationError(f"implausible daily count: {count}")
    return count


def parse_contribution_html(markup: str) -> ParsedPage:
    """Extract daily counts from GitHub's contribution calendar fragment."""
    if not isinstance(markup, str) or not markup.strip():
        raise DataValidationError("empty response")
    parser = _CalendarHTMLParser()
    try:
        parser.feed(markup)
        parser.close()
    except Exception as exc:  # HTMLParser is lenient; this is purely defensive.
        raise DataValidationError(f"unparseable HTML: {type(exc).__name__}") from exc
    if not parser.cells:
        raise DataValidationError("no contribution cells found; GitHub's markup may have changed")
    if len(parser.cells) > MAX_CELLS:
        raise DataValidationError(f"too many calendar cells: {len(parser.cells)}")

    days: list[ParsedDay] = []
    for cell in parser.cells:
        date = parse_iso_date(cell["date"])
        cell_id = cell["id"]
        tooltip = parser.tooltips.get(cell_id) if cell_id else None
        if tooltip is None:
            raise DataValidationError(f"no tooltip for cell on {date.isoformat()}")
        raw_level = cell["level"]
        level: int | None = None
        if raw_level is not None:
            if raw_level not in {"0", "1", "2", "3", "4"}:
                raise DataValidationError(f"invalid level {raw_level[:10]!r} on {date.isoformat()}")
            level = int(raw_level)
        days.append(ParsedDay(date, _count_from_tooltip(tooltip), level))

    reported_total: int | None = None
    heading_match = _HEADING_TOTAL_RE.match(parser.heading)
    if heading_match:
        reported_total = int(heading_match.group(1).replace(",", ""))
    else:
        log_event(logging.WARNING, "heading_unrecognised", heading=parser.heading[:80])
    return ParsedPage(tuple(days), reported_total)


def normalize_days(parsed: Iterable[ParsedDay]) -> ContributionCalendar:
    """Sort, de-duplicate and densify days.

    * Identical duplicate dates collapse; conflicting duplicates raise.
    * Dates missing inside the covered span become zero-contribution days and
      are counted in ``missing_dates`` so callers can reject incomplete data.
    * Counts must be non-negative integers; levels must be 0-4 or None.
    """
    by_date: dict[dt.date, ParsedDay] = {}
    for item in parsed:
        if not isinstance(item.date, dt.date) or isinstance(item.date, dt.datetime):
            raise DataValidationError("day has a non-date value")
        if isinstance(item.count, bool) or not isinstance(item.count, int) or not 0 <= item.count <= MAX_DAILY_COUNT:
            raise DataValidationError(f"invalid contribution count on {item.date}: {item.count!r}")
        if item.level is not None and (isinstance(item.level, bool) or item.level not in (0, 1, 2, 3, 4)):
            raise DataValidationError(f"invalid level on {item.date}: {item.level!r}")
        existing = by_date.get(item.date)
        if existing is not None:
            if (existing.count, existing.level) != (item.count, item.level):
                raise DataValidationError(f"conflicting duplicate entries for {item.date}")
            continue
        by_date[item.date] = item
    if not by_date:
        return ContributionCalendar((), 0)

    first, last = min(by_date), max(by_date)
    span = (last - first).days + 1
    if span > MAX_SPAN_DAYS:
        raise DataValidationError(f"date span of {span} days exceeds {MAX_SPAN_DAYS}")
    max_count = max(item.count for item in by_date.values())
    days: list[ContributionDay] = []
    missing = 0
    for offset in range(span):
        date = first + dt.timedelta(days=offset)
        item = by_date.get(date)
        if item is None:
            missing += 1
            days.append(ContributionDay(date, 0, 0))
        elif item.count == 0:
            days.append(ContributionDay(date, 0, 0))
        else:
            level = level_for_count(item.count, max_count) if item.level is None else max(1, item.level)
            days.append(ContributionDay(date, item.count, level))
    return ContributionCalendar(tuple(days), missing)


def validate_window(calendar: ContributionCalendar, today: dt.date) -> None:
    """Require a complete GitHub "last year" window that is current.

    The window is checked against its own last day (GitHub's idea of today) and
    that day must be within one day of ``today`` (UTC), which tolerates clock
    skew around midnight but rejects stale or future pages.
    """
    if not calendar.days:
        raise DataValidationError("no contribution days were found")
    if calendar.missing_dates:
        raise DataValidationError(f"{calendar.missing_dates} date(s) missing inside the calendar span")
    first, last = calendar.days[0].date, calendar.days[-1].date
    expected_first, _ = one_year_window(last)
    if first != expected_first:
        raise DataValidationError(f"expected window to start {expected_first}, got {first}")
    if abs((last - today).days) > 1:
        raise DataValidationError(f"calendar ends {last} but today is {today} (UTC)")


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #


def find_streaks(days: Sequence[ContributionDay]) -> list[Streak]:
    """Return every run of consecutive days with at least one contribution.

    ``days`` must be a gap-free, date-ordered sequence (a ContributionCalendar
    guarantees this).
    """
    runs: list[Streak] = []
    start: dt.date | None = None
    end: dt.date | None = None
    length = 0
    for day in days:
        if day.count > 0:
            if length == 0:
                start = day.date
            length += 1
            end = day.date
        elif length:
            runs.append(Streak(length, start, end))
            length = 0
    if length:
        runs.append(Streak(length, start, end))
    return runs


def compute_stats(calendar: ContributionCalendar) -> Stats:
    """Compute every displayed statistic from the daily counts.

    * average: total / number of days in the span, rounded half up to 2 places.
    * best day: highest count; the earliest date wins a tie.
    * longest streak: the latest run wins a tie, so a current streak that equals
      the record is reported as the record.
    * current streak: the run ending on the last day, or on the day before it
      when the last day (today) has no contributions yet.
    """
    days = calendar.days
    if not days:
        return Stats(0, 0, 0, None, EMPTY_STREAK, EMPTY_STREAK, None, None, 0)
    total = sum(day.count for day in days)
    count = len(days)
    best: ContributionDay | None = None
    for day in days:
        if day.count > 0 and (best is None or day.count > best.count):
            best = day
    runs = find_streaks(days)
    longest = EMPTY_STREAK
    for run in runs:
        if run.length >= longest.length:
            longest = run
    last_date = days[-1].date
    current = EMPTY_STREAK
    if runs and runs[-1].end is not None and runs[-1].end >= last_date - dt.timedelta(days=1):
        current = runs[-1]
    return Stats(
        total=total,
        day_count=count,
        average_hundredths=(total * 200 + count) // (2 * count),
        best_day=best,
        current_streak=current,
        longest_streak=longest,
        first_date=days[0].date,
        last_date=last_date,
        max_count=max(day.count for day in days),
    )


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #


def format_int(value: int) -> str:
    return f"{value:,}"


def format_average(hundredths: int) -> str:
    return f"{hundredths // 100}.{hundredths % 100:02d}"


def format_date(date: dt.date) -> str:
    return f"{MONTHS[date.month - 1]} {date.day}, {date.year}"


def format_range(start: dt.date | None, end: dt.date | None) -> str:
    """Format an inclusive date range using locale-independent month names."""
    if start is None or end is None:
        return "None"
    if start == end:
        return format_date(start)
    if start.year == end.year:
        return f"{MONTHS[start.month - 1]} {start.day} \u2013 {MONTHS[end.month - 1]} {end.day}, {end.year}"
    return f"{format_date(start)} \u2013 {format_date(end)}"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


# --------------------------------------------------------------------------- #
# SVG rendering
# --------------------------------------------------------------------------- #


def esc(text: str) -> str:
    """Escape text for use as SVG element content or a double-quoted attribute."""
    return _xml_escape(text, {'"': "&quot;", "'": "&apos;"})


def _n(value: float) -> str:
    """Format a coordinate deterministically (max 2 decimals, no ``-0``)."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def shade(color: str, factor: float) -> str:
    """Multiply the RGB channels of ``#RRGGBB`` by ``factor`` (0..1 darkens)."""
    channels = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    return "#{:02X}{:02X}{:02X}".format(*(min(255, max(0, round(c * factor))) for c in channels))


def est_width(text: str, size: float) -> float:
    """Conservative text width estimate used to keep text inside its box."""
    return len(text) * size * GLYPH_WIDTH_EM


def _fit(text: str, size: float, max_width: float) -> str:
    """Return a ``textLength`` attribute only when ``text`` could overflow."""
    if est_width(text, size) <= max_width:
        return ""
    return f' textLength="{_n(max_width)}" lengthAdjust="spacingAndGlyphs"'


def sunday_index(date: dt.date) -> int:
    """Weekday row with Sunday = 0 (matches GitHub's calendar rows)."""
    return (date.weekday() + 1) % 7


def week_column(date: dt.date, first: dt.date) -> int:
    return ((date - first).days + sunday_index(first)) // 7


def block_height(count: int, max_count: int, max_h: float, min_h: float) -> float:
    """Monotonic height: square-root scale so one outlier cannot flatten the rest."""
    if count <= 0 or max_count <= 0:
        return 0.0
    return min_h + (max_h - min_h) * math.sqrt(count / max_count)


@dataclasses.dataclass(frozen=True, slots=True)
class Projection:
    """Isometric projection of calendar space (week, weekday, height)."""

    ox: float
    oy: float
    size: float

    def point(self, week: float, row: float, z: float = 0.0) -> tuple[float, float]:
        return (
            self.ox + (week - row) * COS30 * self.size,
            self.oy + (week + row) * SIN30 * self.size - z,
        )


def plan_projection(week_count: int) -> Projection:
    """Pick the largest tile size that fits the graph panel and centre it."""
    label_space = 34.0
    top_pad = 14.0
    bottom_pad = 12.0
    span = week_count + 7
    width_limit = (PANEL_W - 2 * PANEL_PAD - 18) / (span * COS30)
    height_limit = (PANEL_H - top_pad - bottom_pad - label_space) / (MAX_HEIGHT_RATIO + span * SIN30)
    size = math.floor(min(width_limit, height_limit) * 100) / 100
    graph_w = span * COS30 * size
    graph_h = (MAX_HEIGHT_RATIO + span * SIN30) * size
    left = PANEL_X + (PANEL_W - graph_w) / 2
    slack = PANEL_H - top_pad - bottom_pad - label_space - graph_h
    top = PANEL_Y + top_pad + slack / 2
    return Projection(ox=left + 7 * COS30 * size, oy=top + MAX_HEIGHT_RATIO * size, size=size)


def _poly(points: Sequence[tuple[float, float]]) -> str:
    head, *rest = points
    return "M" + f"{_n(head[0])} {_n(head[1])}" + "".join(f"L{_n(x)} {_n(y)}" for x, y in rest) + "Z"


def _css() -> str:
    rules = [
        f"svg{{font-family:{FONT_STACK}}}",
        f".bg{{fill:{COLOR_BG};stroke:{COLOR_BORDER}}}",
        f".pn{{fill:{COLOR_BG};stroke:{COLOR_BORDER}}}",
        f".cd{{fill:{COLOR_CARD};stroke:{COLOR_BORDER}}}",
        f".h1{{font-size:17px;font-weight:600;fill:{COLOR_GREEN}}}",
        f".h2{{font-size:12px;fill:{COLOR_TEXT}}}",
        f".lb{{font-size:12px;font-weight:600;fill:{COLOR_MUTED}}}",
        f".vl{{font-size:26px;font-weight:600;fill:{COLOR_TEXT}}}",
        f".un{{font-size:13px;font-weight:400;fill:{COLOR_MUTED}}}",
        f".sb{{font-size:11.5px;fill:{COLOR_MUTED}}}",
        f".mn{{font-size:11px;fill:{COLOR_MUTED}}}",
        f".bm{{fill:{COLOR_HIGHLIGHT}}}",
        f".t0{{fill:{LEVEL_COLORS[0]};stroke:{COLOR_BORDER};stroke-opacity:.7;stroke-width:.6}}",
    ]
    for level in range(1, 5):
        top = LEVEL_COLORS[level]
        edge = shade(top, 0.5)
        rules.append(f".t{level}{{fill:{top};stroke:{edge};stroke-width:.5;stroke-linejoin:round}}")
        rules.append(f".l{level}{{fill:{shade(top, LEFT_SHADE)};stroke:{edge};stroke-width:.5;stroke-linejoin:round}}")
        rules.append(f".r{level}{{fill:{shade(top, RIGHT_SHADE)};stroke:{edge};stroke-width:.5;stroke-linejoin:round}}")
    rules.append(f".tb{{fill:{COLOR_HIGHLIGHT};stroke:{COLOR_TEXT};stroke-width:1}}")
    return "".join(rules)


def _render_blocks(calendar: ContributionCalendar, stats: Stats, proj: Projection) -> list[str]:
    first = calendar.days[0].date
    max_h = MAX_HEIGHT_RATIO * proj.size
    min_h = MIN_HEIGHT_RATIO * proj.size
    tiles = []
    for day in calendar.days:
        tiles.append((week_column(day.date, first), sunday_index(day.date), day))
    tiles.sort(key=lambda t: (t[0] + t[1], t[0]))  # painter's order: far to near
    best_date = stats.best_day.date if stats.best_day else None
    out: list[str] = []
    for week, row, day in tiles:
        w0, w1 = week + TILE_INSET, week + 1 - TILE_INSET
        r0, r1 = row + TILE_INSET, row + 1 - TILE_INSET
        height = block_height(day.count, stats.max_count, max_h, min_h)
        top_pts = [proj.point(w0, r0, height), proj.point(w1, r0, height), proj.point(w1, r1, height), proj.point(w0, r1, height)]
        if height > 0:
            left_pts = [top_pts[3], top_pts[2], proj.point(w1, r1), proj.point(w0, r1)]
            right_pts = [top_pts[2], top_pts[1], proj.point(w1, r0), proj.point(w1, r1)]
            out.append(f'<path class="l{day.level}" d="{_poly(left_pts)}"/>')
            out.append(f'<path class="r{day.level}" d="{_poly(right_pts)}"/>')
        css_class = f"t{day.level}" + (" tb" if day.date == best_date else "")
        out.append(f'<path class="{css_class}" d="{_poly(top_pts)}"/>')
    return out


def _month_labels(calendar: ContributionCalendar, proj: Projection, week_count: int) -> list[str]:
    """Month labels rotated 30 degrees along the front-left edge of the grid."""
    first = calendar.days[0].date
    starts: list[tuple[int, dt.date]] = []
    previous: tuple[int, int] | None = None
    for day in calendar.days:
        key = (day.date.year, day.date.month)
        if key != previous:
            starts.append((week_column(day.date, first), day.date))
            previous = key
    labels: list[str] = []
    for index, (column, date) in enumerate(starts):
        next_column = starts[index + 1][0] if index + 1 < len(starts) else week_count
        if next_column - column < 2 or column > week_count - 3:
            continue  # too narrow to label without crowding or clipping
        x, y = proj.point(column, 7)
        x -= 0.5 * 16
        y += COS30 * 16
        labels.append(
            f'<text class="mn" transform="translate({_n(x)} {_n(y)}) rotate(30)">{esc(MONTHS[date.month - 1])}</text>'
        )
    return labels


def _render_legend() -> list[str]:
    x = PANEL_X + PANEL_PAD
    y = PANEL_Y + PANEL_H - 16
    out = [f'<text class="mn" x="{x}" y="{y}">Less</text>']
    cursor = x + est_width("Less", 11) + 6
    for level in range(5):
        out.append(f'<rect class="t{level}" x="{_n(cursor)}" y="{y - 10}" width="11" height="11" rx="2"/>')
        cursor += 15
    out.append(f'<text class="mn" x="{_n(cursor + 2)}" y="{y}">More</text>')
    return out


def _stat_card(index: int, label: str, value: str, unit: str, sub: str, marker: bool = False) -> list[str]:
    x = STATS_X
    y = PANEL_Y + index * (CARD_H + CARD_GAP)
    inner_x = x + 16
    avail = STATS_W - 32
    out = [f'<rect class="cd" x="{x}" y="{y}" width="{STATS_W}" height="{CARD_H}" rx="8"/>']
    out.append(f'<text class="lb" x="{inner_x}" y="{y + 25}"{_fit(label, 12, avail - 20)}>{esc(label)}</text>')
    if marker:  # key for the highlighted block on the graph
        out.append(f'<rect class="bm" x="{x + STATS_W - 16 - 10}" y="{y + 16}" width="10" height="10" rx="2"/>')
    show_unit = bool(unit) and est_width(value, 26) + est_width(unit, 13) <= avail
    line = value + (unit if show_unit else "")
    unit_tspan = f'<tspan class="un">{esc(unit)}</tspan>' if show_unit else ""
    out.append(
        f'<text class="vl" x="{inner_x}" y="{y + 57}"{_fit(line, 26 if not show_unit else 21, avail)}>{esc(value)}{unit_tspan}</text>'
    )
    out.append(f'<text class="sb" x="{inner_x}" y="{y + 77}"{_fit(sub, 11.5, avail)}>{esc(sub)}</text>')
    return out


def _stat_cards(stats: Stats) -> list[str]:
    best = stats.best_day
    current, longest = stats.current_streak, stats.longest_streak
    overall = format_range(stats.first_date, stats.last_date)
    cards = [
        _stat_card(0, "Total contributions", format_int(stats.total), "", overall),
        _stat_card(
            1,
            "Best day",
            format_int(best.count) if best else "0",
            " contributions" if best else "",
            format_date(best.date) if best else "No contributions yet",
            marker=best is not None,
        ),
        _stat_card(2, "Daily average", format_average(stats.average_hundredths), " per day", f"Across {_plural(stats.day_count, 'day')}"),
        _stat_card(
            3,
            "Current streak",
            format_int(current.length),
            " day" if current.length == 1 else " days",
            format_range(current.start, current.end) if current.length else "No active streak",
        ),
        _stat_card(
            4,
            "Longest streak",
            format_int(longest.length),
            " day" if longest.length == 1 else " days",
            format_range(longest.start, longest.end) if longest.length else "No streak yet",
        ),
    ]
    return [line for card in cards for line in card]


def render_svg(user: str, calendar: ContributionCalendar, stats: Stats, generated_at: dt.datetime) -> str:
    """Render the dashboard.  Output depends only on the arguments (deterministic)."""
    validate_username(user)
    if not calendar.days:
        raise DataValidationError("cannot render an empty calendar")
    if generated_at.tzinfo is None:
        raise ValueError("generated_at must be timezone-aware")
    stamp = generated_at.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    first = calendar.days[0].date
    week_count = week_column(calendar.days[-1].date, first) + 1
    proj = plan_projection(week_count)

    best = stats.best_day
    summary = (
        f"{format_int(stats.total)} contributions from {format_date(stats.first_date)} to {format_date(stats.last_date)}. "
        + (f"Best day {format_date(best.date)} with {format_int(best.count)}. " if best else "No contributions in this period. ")
        + f"Current streak {_plural(stats.current_streak.length, 'day')}. Longest streak {_plural(stats.longest_streak.length, 'day')}."
    )

    px, py = PANEL_X, PANEL_Y
    title_x = px + PANEL_W - PANEL_PAD
    title_w = 250
    body: list[str] = [
        f'<rect class="bg" x="0.5" y="0.5" width="{CANVAS_W - 1}" height="{CANVAS_H - 1}" rx="12"/>',
        f'<rect class="pn" x="{px}" y="{py}" width="{PANEL_W}" height="{PANEL_H}" rx="10"/>',
        f'<text class="h1" x="{title_x}" y="{py + 36}" text-anchor="end"{_fit("@" + user, 17, title_w)}>@{esc(user)}</text>',
        f'<text class="h2" x="{title_x}" y="{py + 56}" text-anchor="end">Isometric contribution calendar</text>',
        f'<text class="mn" x="{title_x}" y="{py + 74}" text-anchor="end">Block height follows a square-root scale</text>',
        '<g>',
        *_render_blocks(calendar, stats, proj),
        '</g>',
        *_month_labels(calendar, proj, week_count),
        *_render_legend(),
        *_stat_cards(stats),
        f'<text class="mn" x="{px}" y="{FOOTER_Y}"{_fit("Data: public GitHub contribution calendar for @" + user, 11, 560)}>Data: public GitHub contribution calendar for @{esc(user)}</text>',
        f'<text id="updated-at" class="mn" x="{CANVAS_W - PANEL_X}" y="{FOOTER_Y}" text-anchor="end">Updated {esc(stamp)}</text>',
    ]
    header = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{CANVAS_W}" height="{CANVAS_H}" '
        f'viewBox="0 0 {CANVAS_W} {CANVAS_H}" role="img" aria-labelledby="svg-title svg-desc">'
    )
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        header,
        f'<title id="svg-title">3D contribution calendar for {esc(user)}</title>',
        f'<desc id="svg-desc">{esc(summary)}</desc>',
        f"<style>{_css()}</style>",
        *body,
        "</svg>",
    ]
    return "\n".join(parts) + "\n"


# --------------------------------------------------------------------------- #
# SVG validation
# --------------------------------------------------------------------------- #

_SVG_NS: Final = "http://www.w3.org/2000/svg"
_ALLOWED_TAGS: Final = frozenset({"svg", "title", "desc", "style", "g", "rect", "path", "text", "tspan"})
_ALLOWED_ATTRS: Final = frozenset(
    {
        "id", "class", "d", "x", "y", "width", "height", "rx", "viewBox", "role", "aria-labelledby", "transform",
        "text-anchor", "textLength", "lengthAdjust", "style",
    }
)
_FORBIDDEN_STYLE: Final = re.compile(r"url\s*\(|@import|expression\s*\(|javascript:|behavior\s*:|-moz-binding", re.IGNORECASE)


def validate_svg(svg: str) -> None:
    """Raise SvgValidationError unless ``svg`` is well-formed, static and self-contained."""
    if not isinstance(svg, str) or not svg.strip():
        raise SvgValidationError("SVG is empty")
    if len(svg) > MAX_SVG_CHARS:
        raise SvgValidationError("SVG is unexpectedly large")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", svg, re.IGNORECASE):
        raise SvgValidationError("DOCTYPE and ENTITY declarations are not allowed")
    try:
        root = ET.fromstring(svg.encode("utf-8"))
    except ET.ParseError as exc:
        raise SvgValidationError(f"SVG is not well-formed XML: {exc}") from exc
    if root.tag != f"{{{_SVG_NS}}}svg":
        raise SvgValidationError("root element is not an SVG element")
    for element in root.iter():
        if not isinstance(element.tag, str) or not element.tag.startswith(f"{{{_SVG_NS}}}"):
            raise SvgValidationError("elements outside the SVG namespace are not allowed")
        name = element.tag.rsplit("}", 1)[1]
        if name not in _ALLOWED_TAGS:
            raise SvgValidationError(f"element <{name}> is not allowed")
        for attr, value in element.attrib.items():
            if attr not in _ALLOWED_ATTRS:
                raise SvgValidationError(f"attribute {attr!r} on <{name}> is not allowed")
            if re.search(r"javascript:|data:|url\s*\(", value, re.IGNORECASE):
                raise SvgValidationError(f"attribute {attr!r} contains a forbidden value")
        if name == "style" and _FORBIDDEN_STYLE.search(element.text or ""):
            raise SvgValidationError("stylesheet contains a forbidden construct")
    if not root.get("viewBox"):
        raise SvgValidationError("missing viewBox")


# --------------------------------------------------------------------------- #
# File output
# --------------------------------------------------------------------------- #


def mask_timestamp(svg: str) -> str:
    """Blank the update timestamp so two renders can be compared on content."""
    return TIMESTAMP_RE.sub(r"\1\2", svg)


def atomic_write_text(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` so readers never see a partial file.

    The data goes to a temporary file in the same directory, is flushed to disk
    and then moved over the target with ``os.replace`` (atomic on Windows and
    POSIX).  On any failure the temporary file is removed and the original
    target is left untouched.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise


def write_if_changed(path: Path, svg: str) -> str:
    """Write ``svg`` unless the file already has the same content.

    A difference confined to the "Updated ..." timestamp does not count, so the
    workflow never creates a commit purely because the clock moved.  Returns
    ``"updated"`` or ``"unchanged"``.
    """
    if path.exists():
        try:
            existing = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            existing = None
        if existing is not None and mask_timestamp(existing) == mask_timestamp(svg):
            return "unchanged"
    atomic_write_text(path, svg)
    return "updated"


# --------------------------------------------------------------------------- #
# Orchestration and CLI
# --------------------------------------------------------------------------- #


def check_reported_total(page: ParsedPage, calendar: ContributionCalendar) -> None:
    """Cross-check the daily counts against the total in GitHub's page heading."""
    if page.reported_total is None:
        return
    computed = sum(day.count for day in calendar.days)
    if computed != page.reported_total:
        raise DataValidationError(f"daily counts sum to {computed} but the page reports {page.reported_total}")


def generate(
    user: str,
    output: Path,
    *,
    today: dt.date | None = None,
    now: dt.datetime | None = None,
    fetch: Callable[[str], str] = fetch_contribution_html,
    markup: str | None = None,
) -> str:
    """Fetch, validate, render and (if changed) write the SVG.

    Any failure raises before ``output`` is touched, so the previous graph
    survives.  Returns ``"updated"`` or ``"unchanged"``.
    """
    validate_username(user)
    now = now or dt.datetime.now(dt.timezone.utc)
    today = today or now.astimezone(dt.timezone.utc).date()
    page = parse_contribution_html(markup if markup is not None else fetch(user))
    calendar = normalize_days(page.days)
    validate_window(calendar, today)
    check_reported_total(page, calendar)
    stats = compute_stats(calendar)
    log_event(
        logging.INFO, "stats", days=stats.day_count, total=stats.total,
        current_streak=stats.current_streak.length, longest_streak=stats.longest_streak.length,
    )
    svg = render_svg(user, calendar, stats, now)
    validate_svg(svg)
    result = write_if_changed(output, svg)
    log_event(logging.INFO, "write", result=result, path=output)
    return result


def _annotation_escape(message: str) -> str:
    """Escape text for a GitHub Actions workflow command (prevents log injection)."""
    return message[:300].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Generate the 3D GitHub contribution graph SVG.")
    parser.add_argument("--user", default=os.environ.get("GITHUB_REPOSITORY_OWNER") or "13msrajput", help="GitHub username")
    parser.add_argument("--output", type=Path, default=root / "assets" / "contributions-3d.svg", help="SVG path to write")
    parser.add_argument("--validate", type=Path, metavar="SVG", help="only validate an existing SVG and exit")
    parser.add_argument("--today", type=dt.date.fromisoformat, help="override today's UTC date (YYYY-MM-DD)")
    parser.add_argument("--input-html", type=Path, help="use a saved calendar page instead of the network (debugging)")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point.  Exit code 0 = success, 1 = failure, 2 = bad usage."""
    args = _parse_args(argv)
    configure_logging(args.verbose)
    try:
        if args.validate:
            validate_svg(args.validate.read_text(encoding="utf-8"))
            print(f"valid: {args.validate}")
            return 0
        markup = args.input_html.read_text(encoding="utf-8") if args.input_html else None
        result = generate(args.user, args.output, today=args.today, markup=markup)
        print(f"result={result} path={args.output}")
        return 0
    except ValueError as exc:  # invalid arguments such as a bad username
        log_event(logging.ERROR, "invalid_input", error=str(exc))
        return 2
    except (ContributionError, OSError, UnicodeDecodeError) as exc:
        log_event(logging.ERROR, "failed", error_type=type(exc).__name__, error=str(exc)[:300])
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::error title=Contribution graph not updated::{_annotation_escape(str(exc))}")
        log_event(logging.ERROR, "previous_output_preserved", path=args.output)
        return 1


if __name__ == "__main__":
    sys.exit(main())
