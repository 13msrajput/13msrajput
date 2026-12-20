"""Offline unit tests for scripts/generate_contributions.py.

No test touches the network: HTTP is replaced by fake openers, and every file
operation happens inside a temporary directory.  Run from the repository root::

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import datetime as dt
import http.client
import io
import logging
import sys
import tempfile
import unittest
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import generate_contributions as gc  # noqa: E402

logging.getLogger("contribution_graph").addHandler(logging.NullHandler())
logging.getLogger("contribution_graph").propagate = False

D = dt.date
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 20, 2, 17, tzinfo=UTC)
TODAY = D(2026, 12, 20)
SVG_NS = "{http://www.w3.org/2000/svg}"


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


def window_counts(today: dt.date, counts: dict[dt.date, int] | None = None) -> dict[dt.date, int]:
    """A complete one-year window of zeros with ``counts`` applied."""
    start, end = gc.one_year_window(today)
    days = {start + dt.timedelta(days=i): 0 for i in range((end - start).days + 1)}
    days.update(counts or {})
    return days


def make_page(days: dict[dt.date, int], *, total: int | str | None = "auto", with_levels: bool = True, tooltips: bool = True) -> str:
    """Build markup shaped like GitHub's contribution calendar fragment."""
    cells = []
    for index, (date, count) in enumerate(sorted(days.items())):
        cell_id = f"contribution-day-component-{date.weekday()}-{index}"
        level = gc.level_for_count(count, max(days.values()))
        level_attr = f' data-level="{level}"' if with_levels else ""
        text = "No contributions" if count == 0 else f"{count:,} contribution{'s' if count != 1 else ''}"
        cells.append(f'<td tabindex="0" data-ix="{index}" data-date="{date.isoformat()}" id="{cell_id}"{level_attr} class="ContributionCalendar-day"></td>')
        if tooltips:
            cells.append(f'<tool-tip for="{cell_id}" class="sr-only">{text} on {date.isoformat()}.</tool-tip>')
    heading_total = sum(days.values()) if total == "auto" else total
    heading = "" if heading_total is None else f'<h2 class="f4">\n  {heading_total:,}\n  contributions\n  in the last year\n</h2>' if isinstance(heading_total, int) else f"<h2>{heading_total}</h2>"
    return f'<div class="js-yearly-contributions">{heading}<table><tbody><tr>{"".join(cells)}</tr></tbody></table></div>'


def calendar_from(start: dt.date, counts: list[int]) -> gc.ContributionCalendar:
    parsed = [gc.ParsedDay(start + dt.timedelta(days=i), c, None) for i, c in enumerate(counts)]
    return gc.normalize_days(parsed)


def full_calendar(counts: dict[dt.date, int] | None = None, today: dt.date = TODAY) -> gc.ContributionCalendar:
    page = gc.parse_contribution_html(make_page(window_counts(today, counts)))
    return gc.normalize_days(page.days)


def render(counts: dict[dt.date, int] | None = None, user: str = "13msrajput") -> str:
    calendar = full_calendar(counts)
    return gc.render_svg(user, calendar, gc.compute_stats(calendar), NOW)


class FakeResponse:
    def __init__(self, body: bytes | str = b"", status: int = 200, url: str = "https://github.com/users/x/contributions") -> None:
        self.body = body.encode() if isinstance(body, str) else body
        self.status = status
        self.url = url

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def read(self, limit: int = -1) -> bytes:
        return self.body if limit < 0 else self.body[:limit]

    def geturl(self) -> str:
        return self.url


def http_error(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = http.client.HTTPMessage()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://github.com/x", code, "err", headers, io.BytesIO(b""))


class ScriptedOpener:
    """Returns or raises the scripted items one per call."""

    def __init__(self, *script: object) -> None:
        self.script = list(script)
        self.calls = 0
        self.requests: list[object] = []

    def __call__(self, request: object, timeout: float | None = None) -> FakeResponse:
        self.calls += 1
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item  # type: ignore[return-value]


# --------------------------------------------------------------------------- #
# Dates, validation helpers, formatting
# --------------------------------------------------------------------------- #


class DateTests(unittest.TestCase):
    def test_standard_window_has_365_days(self) -> None:
        start, end = gc.one_year_window(D(2026, 12, 20))
        self.assertEqual((start, end), (D(2025, 12, 21), D(2026, 12, 20)))
        self.assertEqual((end - start).days + 1, 365)

    def test_window_containing_leap_day_has_366_days(self) -> None:
        start, end = gc.one_year_window(D(2025, 2, 28))
        self.assertEqual(start, D(2024, 2, 29))
        self.assertEqual((end - start).days + 1, 366)

    def test_leap_day_today_uses_feb_28_anniversary(self) -> None:
        start, end = gc.one_year_window(D(2024, 2, 29))
        self.assertEqual(start, D(2023, 3, 1))
        self.assertEqual((end - start).days + 1, 366)

    def test_year_and_month_boundaries(self) -> None:
        self.assertEqual(gc.one_year_window(D(2026, 1, 1))[0], D(2025, 1, 2))
        self.assertEqual(gc.one_year_window(D(2026, 3, 1))[0], D(2025, 3, 2))
        self.assertEqual(gc.one_year_window(D(2026, 12, 31))[0], D(2026, 1, 1))

    def test_parse_iso_date_accepts_only_strict_format(self) -> None:
        self.assertEqual(gc.parse_iso_date("2024-02-29"), D(2024, 2, 29))
        for bad in ("2023-02-29", "2026-13-01", "2026-1-1", "20261220", "2026-12-20T00:00", "", None, 5):
            with self.subTest(bad=bad), self.assertRaises(gc.DataValidationError):
                gc.parse_iso_date(bad)

    def test_sunday_index_and_week_column(self) -> None:
        self.assertEqual(gc.sunday_index(D(2026, 12, 20)), 0)  # a Sunday
        self.assertEqual(gc.sunday_index(D(2026, 12, 26)), 6)  # a Saturday
        first = D(2025, 12, 21)  # Sunday
        self.assertEqual(gc.week_column(D(2025, 12, 27), first), 0)
        self.assertEqual(gc.week_column(D(2025, 12, 28), first), 1)
        mid_week = D(2025, 12, 24)  # Wednesday: first column is partial
        self.assertEqual(gc.week_column(D(2025, 12, 27), mid_week), 0)
        self.assertEqual(gc.week_column(D(2025, 12, 28), mid_week), 1)

    def test_format_range(self) -> None:
        self.assertEqual(gc.format_range(D(2026, 12, 9), D(2026, 12, 20)), "Dec 9 \u2013 Dec 20, 2026")
        self.assertEqual(gc.format_range(D(2025, 12, 30), D(2026, 1, 2)), "Dec 30, 2025 \u2013 Jan 2, 2026")
        self.assertEqual(gc.format_range(D(2026, 5, 5), D(2026, 5, 5)), "May 5, 2026")
        self.assertEqual(gc.format_range(None, None), "None")

    def test_username_validation(self) -> None:
        for good in ("13msrajput", "a", "a-b", "A1-b2-c3", "x" * 39):
            self.assertEqual(gc.validate_username(good), good)
        for bad in ("", "-a", "a-", "a--b", "a b", "a/b", "a" * 40, "<script>", "a\nb", "名前", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gc.validate_username(bad)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Parsing and normalisation
# --------------------------------------------------------------------------- #


class ParsingTests(unittest.TestCase):
    def test_parses_counts_dates_levels_and_heading(self) -> None:
        days = window_counts(TODAY, {D(2026, 3, 1): 1, D(2026, 3, 2): 1234})
        page = gc.parse_contribution_html(make_page(days))
        self.assertEqual(len(page.days), 365)
        by_date = {d.date: d for d in page.days}
        self.assertEqual(by_date[D(2026, 3, 1)].count, 1)
        self.assertEqual(by_date[D(2026, 3, 2)].count, 1234)  # thousands separator
        self.assertEqual(by_date[D(2026, 3, 3)].count, 0)
        self.assertEqual(by_date[D(2026, 3, 2)].level, 4)
        self.assertEqual(page.reported_total, 1235)

    def test_row_major_cell_order_is_irrelevant(self) -> None:
        days = window_counts(TODAY, {D(2026, 6, 1): 3})
        markup = make_page(days)
        page = gc.parse_contribution_html(markup)
        calendar = gc.normalize_days(reversed(page.days))
        self.assertEqual(calendar.days[0].date, D(2025, 12, 21))
        self.assertEqual(calendar.days[-1].date, TODAY)

    def test_missing_levels_are_derived(self) -> None:
        page = gc.parse_contribution_html(make_page(window_counts(TODAY, {D(2026, 6, 1): 8, D(2026, 6, 2): 2}), with_levels=False))
        calendar = gc.normalize_days(page.days)
        levels = {d.date: d.level for d in calendar.days}
        self.assertEqual(levels[D(2026, 6, 1)], 4)
        self.assertEqual(levels[D(2026, 6, 2)], 1)
        self.assertEqual(levels[D(2026, 6, 3)], 0)

    def test_unrecognised_heading_is_tolerated(self) -> None:
        page = gc.parse_contribution_html(make_page(window_counts(TODAY), total="Something else"))
        self.assertIsNone(page.reported_total)

    def test_malformed_inputs_are_rejected(self) -> None:
        good = make_page(window_counts(TODAY, {D(2026, 6, 1): 2}))
        cases = {
            "empty": "",
            "whitespace": "   \n",
            "not html": "just some text",
            "login page": "<html><body><h1>Sign in</h1></body></html>",
            "no tooltips": make_page(window_counts(TODAY), tooltips=False),
            "bad date": good.replace('data-date="2026-06-01"', 'data-date="2026-06-31"', 1),
            "bad level": good.replace('data-level="0"', 'data-level="9"', 1),
            "odd tooltip": good.replace("No contributions on", "Lots of fun on", 1),
        }
        for name, markup in cases.items():
            with self.subTest(name), self.assertRaises(gc.DataValidationError):
                gc.parse_contribution_html(markup)

    def test_non_string_input_rejected(self) -> None:
        with self.assertRaises(gc.DataValidationError):
            gc.parse_contribution_html(None)  # type: ignore[arg-type]

    def test_too_many_cells_rejected(self) -> None:
        days = {D(2024, 1, 1) + dt.timedelta(days=i): 0 for i in range(gc.MAX_CELLS + 1)}
        with self.assertRaises(gc.DataValidationError):
            gc.parse_contribution_html(make_page(days))

    def test_implausible_count_rejected(self) -> None:
        markup = make_page(window_counts(TODAY, {D(2026, 6, 1): 5})).replace("5 contributions", "99,999,999 contributions")
        with self.assertRaises(gc.DataValidationError):
            gc.parse_contribution_html(markup)

    def test_reported_total_cross_check(self) -> None:
        days = window_counts(TODAY, {D(2026, 6, 1): 5})
        bad_page = gc.parse_contribution_html(make_page(days, total=6))
        calendar = gc.normalize_days(bad_page.days)
        with self.assertRaises(gc.DataValidationError):
            gc.check_reported_total(bad_page, calendar)
        good_page = gc.parse_contribution_html(make_page(days))
        gc.check_reported_total(good_page, gc.normalize_days(good_page.days))


class NormalizeTests(unittest.TestCase):
    def test_empty_dataset(self) -> None:
        calendar = gc.normalize_days([])
        self.assertEqual(calendar.days, ())
        self.assertEqual(gc.compute_stats(calendar), gc.Stats(0, 0, 0, None, gc.EMPTY_STREAK, gc.EMPTY_STREAK, None, None, 0))
        with self.assertRaises(gc.DataValidationError):
            gc.validate_window(calendar, TODAY)

    def test_identical_duplicates_collapse(self) -> None:
        day = gc.ParsedDay(D(2026, 1, 1), 3, 2)
        calendar = gc.normalize_days([day, day])
        self.assertEqual(len(calendar.days), 1)
        self.assertEqual(calendar.days[0].count, 3)

    def test_conflicting_duplicates_rejected(self) -> None:
        with self.assertRaises(gc.DataValidationError):
            gc.normalize_days([gc.ParsedDay(D(2026, 1, 1), 3, 2), gc.ParsedDay(D(2026, 1, 1), 4, 2)])

    def test_missing_dates_are_zero_filled_and_counted(self) -> None:
        calendar = gc.normalize_days([gc.ParsedDay(D(2026, 1, 1), 1, 1), gc.ParsedDay(D(2026, 1, 4), 2, 4)])
        self.assertEqual([d.date.day for d in calendar.days], [1, 2, 3, 4])
        self.assertEqual([d.count for d in calendar.days], [1, 0, 0, 2])
        self.assertEqual(calendar.missing_dates, 2)

    def test_invalid_counts_rejected(self) -> None:
        for bad in (-1, True, 1.5, "3", None, gc.MAX_DAILY_COUNT + 1):
            with self.subTest(bad=bad), self.assertRaises(gc.DataValidationError):
                gc.normalize_days([gc.ParsedDay(D(2026, 1, 1), bad, None)])  # type: ignore[arg-type]

    def test_invalid_levels_rejected(self) -> None:
        for bad in (-1, 5, True):
            with self.subTest(bad=bad), self.assertRaises(gc.DataValidationError):
                gc.normalize_days([gc.ParsedDay(D(2026, 1, 1), 1, bad)])  # type: ignore[arg-type]

    def test_excessive_span_rejected(self) -> None:
        with self.assertRaises(gc.DataValidationError):
            gc.normalize_days([gc.ParsedDay(D(2020, 1, 1), 0, 0), gc.ParsedDay(D(2026, 1, 1), 0, 0)])

    def test_zero_count_always_level_zero_and_nonzero_at_least_one(self) -> None:
        calendar = gc.normalize_days([gc.ParsedDay(D(2026, 1, 1), 0, 3), gc.ParsedDay(D(2026, 1, 2), 5, 0)])
        self.assertEqual([d.level for d in calendar.days], [0, 1])

    def test_level_for_count(self) -> None:
        self.assertEqual([gc.level_for_count(c, 8) for c in (0, 1, 2, 3, 4, 5, 6, 7, 8)], [0, 1, 1, 2, 2, 3, 3, 4, 4])
        self.assertEqual(gc.level_for_count(5, 0), 0)


class WindowValidationTests(unittest.TestCase):
    def test_complete_window_accepted(self) -> None:
        gc.validate_window(full_calendar(), TODAY)

    def test_leap_window_accepted(self) -> None:
        today = D(2025, 2, 28)
        page = gc.parse_contribution_html(make_page(window_counts(today)))
        calendar = gc.normalize_days(page.days)
        self.assertEqual(len(calendar.days), 366)
        gc.validate_window(calendar, today)

    def test_gap_rejected(self) -> None:
        days = window_counts(TODAY)
        del days[D(2026, 5, 5)]
        calendar = gc.normalize_days(gc.parse_contribution_html(make_page(days)).days)
        with self.assertRaises(gc.DataValidationError):
            gc.validate_window(calendar, TODAY)

    def test_short_window_rejected(self) -> None:
        days = {d: c for d, c in window_counts(TODAY).items() if d >= D(2026, 6, 1)}
        calendar = gc.normalize_days(gc.parse_contribution_html(make_page(days)).days)
        with self.assertRaises(gc.DataValidationError):
            gc.validate_window(calendar, TODAY)

    def test_stale_and_future_pages_rejected(self) -> None:
        calendar = full_calendar()
        gc.validate_window(calendar, TODAY + dt.timedelta(days=1))
        gc.validate_window(calendar, TODAY - dt.timedelta(days=1))
        for offset in (2, -2, 30):
            with self.subTest(offset=offset), self.assertRaises(gc.DataValidationError):
                gc.validate_window(calendar, TODAY + dt.timedelta(days=offset))


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #


class StatsTests(unittest.TestCase):
    def test_total_average_and_best_day(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [0, 3, 0, 5, 0, 5, 1]))
        self.assertEqual(stats.total, 14)
        self.assertEqual(stats.day_count, 7)
        self.assertEqual(stats.average_hundredths, 200)
        self.assertEqual(gc.format_average(stats.average_hundredths), "2.00")
        self.assertEqual(stats.best_day.date, D(2026, 1, 4))  # earliest of the tied maxima
        self.assertEqual(stats.best_day.count, 5)
        self.assertEqual(stats.max_count, 5)

    def test_average_rounds_half_up_without_floats(self) -> None:
        self.assertEqual(gc.compute_stats(calendar_from(D(2026, 1, 1), [1, 0, 0])).average_hundredths, 33)
        self.assertEqual(gc.compute_stats(calendar_from(D(2026, 1, 1), [2, 0, 0])).average_hundredths, 67)
        self.assertEqual(gc.compute_stats(calendar_from(D(2026, 1, 1), [1, 0, 0, 0, 0, 0, 0, 0])).average_hundredths, 13)  # 12.5 -> 13
        self.assertEqual(gc.format_average(5), "0.05")
        self.assertEqual(gc.format_average(1234), "12.34")

    def test_all_zero_calendar(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [0] * 10))
        self.assertEqual((stats.total, stats.average_hundredths, stats.max_count), (0, 0, 0))
        self.assertIsNone(stats.best_day)
        self.assertEqual(stats.current_streak, gc.EMPTY_STREAK)
        self.assertEqual(stats.longest_streak, gc.EMPTY_STREAK)

    def test_current_streak_ends_today(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [0, 1, 1, 1]))
        self.assertEqual(stats.current_streak, gc.Streak(3, D(2026, 1, 2), D(2026, 1, 4)))

    def test_current_streak_survives_an_empty_today(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [0, 1, 1, 1, 0]))
        self.assertEqual(stats.current_streak, gc.Streak(3, D(2026, 1, 2), D(2026, 1, 4)))

    def test_current_streak_broken_after_two_empty_days(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [1, 1, 1, 0, 0]))
        self.assertEqual(stats.current_streak, gc.EMPTY_STREAK)
        self.assertEqual(stats.longest_streak.length, 3)

    def test_longest_streak_prefers_latest_on_tie(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [1, 1, 0, 1, 1, 0, 1]))
        self.assertEqual(stats.longest_streak, gc.Streak(2, D(2026, 1, 4), D(2026, 1, 5)))

    def test_current_equal_to_record_is_reported_as_record(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [1, 1, 0, 1, 1]))
        self.assertEqual(stats.longest_streak, stats.current_streak)

    def test_single_day_history(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [4]))
        self.assertEqual((stats.total, stats.current_streak.length, stats.longest_streak.length), (4, 1, 1))

    def test_streak_across_leap_day(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2024, 2, 27), [1, 1, 1, 1, 1]))
        self.assertEqual(stats.longest_streak, gc.Streak(5, D(2024, 2, 27), D(2024, 3, 2)))
        self.assertEqual(stats.longest_streak.start + dt.timedelta(days=2), D(2024, 2, 29))

    def test_streak_across_year_boundary(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2025, 12, 30), [2, 0, 1, 1, 1, 0]))
        self.assertEqual(stats.longest_streak, gc.Streak(3, D(2026, 1, 1), D(2026, 1, 3)))
        stats = gc.compute_stats(calendar_from(D(2025, 12, 30), [2, 3, 1, 1]))
        self.assertEqual(gc.format_range(stats.longest_streak.start, stats.longest_streak.end), "Dec 30, 2025 \u2013 Jan 2, 2026")

    def test_streak_across_month_boundary(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 30), [1, 1, 1, 1]))
        self.assertEqual(stats.longest_streak.end, D(2026, 2, 2))

    def test_exceptionally_high_counts(self) -> None:
        stats = gc.compute_stats(calendar_from(D(2026, 1, 1), [gc.MAX_DAILY_COUNT, 1, 0]))
        self.assertEqual(stats.total, gc.MAX_DAILY_COUNT + 1)
        self.assertEqual(stats.best_day.count, gc.MAX_DAILY_COUNT)
        self.assertEqual(gc.format_int(stats.total), "1,000,001")

    def test_missing_dates_count_as_zero_in_streaks(self) -> None:
        calendar = gc.normalize_days([gc.ParsedDay(D(2026, 1, 1), 1, 1), gc.ParsedDay(D(2026, 1, 3), 1, 1)])
        self.assertEqual(gc.compute_stats(calendar).longest_streak.length, 1)

    def test_real_window_stats_match_manual_counts(self) -> None:
        counts = {D(2026, 12, 18): 2, D(2026, 12, 19): 5, D(2026, 12, 20): 1, D(2026, 6, 1): 9}
        stats = gc.compute_stats(full_calendar(counts))
        self.assertEqual(stats.total, 17)
        self.assertEqual(stats.day_count, 365)
        self.assertEqual(gc.format_average(stats.average_hundredths), "0.05")
        self.assertEqual(stats.current_streak, gc.Streak(3, D(2026, 12, 18), D(2026, 12, 20)))
        self.assertEqual(stats.best_day.date, D(2026, 6, 1))
        self.assertEqual((stats.first_date, stats.last_date), (D(2025, 12, 21), TODAY))


# --------------------------------------------------------------------------- #
# Network behaviour
# --------------------------------------------------------------------------- #


class FetchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sleeps: list[float] = []

    def fetch(self, opener: ScriptedOpener, **kwargs: object) -> str:
        return gc.fetch_contribution_html("13msrajput", opener=opener, sleep=self.sleeps.append, **kwargs)  # type: ignore[arg-type]

    def test_success_sets_headers_and_url(self) -> None:
        opener = ScriptedOpener(FakeResponse("<td>ok</td>"))
        self.assertEqual(self.fetch(opener), "<td>ok</td>")
        request = opener.requests[0]
        self.assertEqual(request.full_url, "https://github.com/users/13msrajput/contributions")  # type: ignore[attr-defined]
        self.assertIn("contribution-graph-generator", request.get_header("User-agent"))  # type: ignore[attr-defined]
        self.assertNotIn("Authorization", {k.title() for k in request.headers})  # type: ignore[attr-defined]
        self.assertEqual(self.sleeps, [])

    def test_retries_transient_http_errors_with_exponential_backoff(self) -> None:
        opener = ScriptedOpener(http_error(503), http_error(502), http_error(500), FakeResponse("done"))
        self.assertEqual(self.fetch(opener), "done")
        self.assertEqual(opener.calls, 4)
        self.assertEqual(self.sleeps, [2.0, 4.0, 8.0])

    def test_gives_up_after_bounded_attempts(self) -> None:
        opener = ScriptedOpener(*[http_error(503) for _ in range(4)])
        with self.assertRaises(gc.FetchError):
            self.fetch(opener)
        self.assertEqual(opener.calls, 4)
        self.assertEqual(self.sleeps, [2.0, 4.0, 8.0])

    def test_backoff_is_capped(self) -> None:
        opener = ScriptedOpener(*[http_error(503) for _ in range(6)])
        with self.assertRaises(gc.FetchError):
            self.fetch(opener, max_attempts=6, base_delay=10.0, max_delay=25.0)
        self.assertEqual(self.sleeps, [10.0, 20.0, 25.0, 25.0, 25.0])

    def test_rate_limit_honours_retry_after_within_cap(self) -> None:
        opener = ScriptedOpener(http_error(429, "7"), http_error(429, "3600"), http_error(429, "99999"), FakeResponse("ok"))
        self.assertEqual(self.fetch(opener), "ok")
        # 7s honoured; 3600s capped at 30s; an absurd 99999s value is ignored in favour of normal backoff (2*2**2).
        self.assertEqual(self.sleeps, [7.0, 30.0, 8.0])

    def test_not_found_is_not_retried(self) -> None:
        opener = ScriptedOpener(http_error(404))
        with self.assertRaises(gc.FetchError):
            self.fetch(opener)
        self.assertEqual((opener.calls, self.sleeps), (1, []))

    def test_other_client_errors_are_not_retried(self) -> None:
        for code in (400, 401, 403, 410):
            with self.subTest(code=code):
                opener = ScriptedOpener(http_error(code))
                with self.assertRaises(gc.FetchError):
                    self.fetch(opener)
                self.assertEqual(opener.calls, 1)

    def test_network_failures_are_retried(self) -> None:
        for failure in (TimeoutError("t"), urllib.error.URLError("dns"), ConnectionResetError("reset"), http.client.IncompleteRead(b"x")):
            with self.subTest(failure=type(failure).__name__):
                self.sleeps.clear()
                opener = ScriptedOpener(failure, FakeResponse("ok"))
                self.assertEqual(self.fetch(opener), "ok")
                self.assertEqual(self.sleeps, [2.0])

    def test_persistent_network_failure_raises_fetch_error(self) -> None:
        opener = ScriptedOpener(*[TimeoutError("t") for _ in range(4)])
        with self.assertRaises(gc.FetchError):
            self.fetch(opener)

    def test_oversized_response_rejected(self) -> None:
        opener = ScriptedOpener(FakeResponse(b"x" * (gc.MAX_RESPONSE_BYTES + 10)))
        with self.assertRaises(gc.FetchError):
            self.fetch(opener)
        self.assertEqual(opener.calls, 1)

    def test_redirect_to_other_host_rejected(self) -> None:
        opener = ScriptedOpener(FakeResponse("x", url="https://evil.example/login"))
        with self.assertRaises(gc.FetchError):
            self.fetch(opener)

    def test_unexpected_status_and_bad_encoding_rejected(self) -> None:
        with self.assertRaises(gc.FetchError):
            self.fetch(ScriptedOpener(FakeResponse("x", status=202)))
        with self.assertRaises(gc.DataValidationError):
            self.fetch(ScriptedOpener(FakeResponse(b"\xff\xfe\x00bad")))

    def test_invalid_arguments(self) -> None:
        with self.assertRaises(ValueError):
            gc.fetch_contribution_html("bad name", opener=ScriptedOpener())
        with self.assertRaises(ValueError):
            gc.fetch_contribution_html("ok", opener=ScriptedOpener(), max_attempts=0)


# --------------------------------------------------------------------------- #
# SVG rendering
# --------------------------------------------------------------------------- #

FONT_SIZES = {"h1": 17.0, "h2": 12.0, "lb": 12.0, "vl": 26.0, "un": 13.0, "sb": 11.5, "mn": 11.0}


def text_extent(element: ET.Element) -> tuple[float, float]:
    """(left, right) estimate for a non-rotated <text> element."""
    size = FONT_SIZES[element.get("class", "").split()[0]]
    x = float(element.get("x"))
    if element.get("textLength"):
        width = float(element.get("textLength"))
    else:
        width = gc.est_width(element.text or "", size)
        for tspan in element:
            width += gc.est_width(tspan.text or "", FONT_SIZES[tspan.get("class")])
    return (x - width, x) if element.get("text-anchor") == "end" else (x, x + width)


class SvgRenderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.counts = {D(2026, 6, 1): 40, D(2026, 6, 2): 1, D(2026, 6, 3): 10, D(2026, 12, 19): 3, D(2026, 12, 20): 2}
        self.svg = render(self.counts)
        self.root = ET.fromstring(self.svg.encode())

    def test_valid_xml_and_passes_validation(self) -> None:
        self.assertEqual(self.root.tag, SVG_NS + "svg")
        self.assertEqual(self.root.get("viewBox"), f"0 0 {gc.CANVAS_W} {gc.CANVAS_H}")
        gc.validate_svg(self.svg)

    def test_rendering_is_deterministic(self) -> None:
        self.assertEqual(self.svg, render(self.counts))

    def test_only_timestamp_changes_between_runs(self) -> None:
        calendar = full_calendar(self.counts)
        later = gc.render_svg("13msrajput", calendar, gc.compute_stats(calendar), NOW + dt.timedelta(hours=5))
        self.assertNotEqual(self.svg, later)
        self.assertEqual(gc.mask_timestamp(self.svg), gc.mask_timestamp(later))

    def test_one_top_face_per_day_and_sides_only_for_nonzero(self) -> None:
        paths = list(self.root.iter(SVG_NS + "path"))
        tops = [p for p in paths if p.get("class", "")[0] == "t"]
        sides = [p for p in paths if p.get("class", "")[0] in "lr"]
        self.assertEqual(len(tops), 365)
        self.assertEqual(len(sides), 2 * 5)

    def test_all_text_is_ascii_safe_xml_and_contains_real_numbers(self) -> None:
        text = " ".join(self.root.itertext())
        self.assertIn("56", text)  # total 40+1+10+3+2
        self.assertIn("Jun 1, 2026", text)
        self.assertIn("Dec 21, 2025 \u2013 Dec 20, 2026", text)
        self.assertIn("Updated 2026-12-20 02:17 UTC", text)
        self.assertIn("2 days", text)  # current streak Dec 19-20

    def test_height_scale_is_monotonic_and_bounded(self) -> None:
        heights = [gc.block_height(c, 100, 50.0, 4.0) for c in range(0, 101)]
        self.assertEqual(heights[0], 0.0)
        self.assertEqual(heights[100], 50.0)
        self.assertTrue(all(a < b for a, b in zip(heights[1:], heights[2:])))
        self.assertGreaterEqual(heights[1], 4.0)
        self.assertEqual(gc.block_height(5, 0, 50.0, 4.0), 0.0)

    def test_huge_counts_do_not_break_layout(self) -> None:
        svg = render({D(2026, 6, 1): gc.MAX_DAILY_COUNT, D(2026, 6, 2): 1})
        gc.validate_svg(svg)
        self.assertIn("1,000,001", " ".join(ET.fromstring(svg.encode()).itertext()))
        self.assertNotIn("nan", svg.lower())
        self.assertNotIn("inf", svg.lower().replace("info", ""))

    def test_all_zero_calendar_renders_flat_grid(self) -> None:
        svg = render({})
        root = ET.fromstring(svg.encode())
        gc.validate_svg(svg)
        classes = [p.get("class") for p in root.iter(SVG_NS + "path")]
        self.assertEqual(set(classes), {"t0"})
        text = " ".join(root.itertext())
        self.assertIn("No contributions yet", text)
        self.assertIn("No active streak", text)

    def test_best_day_is_highlighted_exactly_once(self) -> None:
        highlighted = [p for p in self.root.iter(SVG_NS + "path") if "tb" in p.get("class", "").split()]
        self.assertEqual(len(highlighted), 1)

    def test_leap_year_window_renders_366_tops(self) -> None:
        today = D(2025, 2, 28)
        page = gc.parse_contribution_html(make_page(window_counts(today, {D(2024, 2, 29): 7})))
        calendar = gc.normalize_days(page.days)
        svg = gc.render_svg("13msrajput", calendar, gc.compute_stats(calendar), NOW)
        tops = [p for p in ET.fromstring(svg.encode()).iter(SVG_NS + "path") if p.get("class", "")[0] == "t"]
        self.assertEqual(len(tops), 366)
        self.assertIn("Feb 29, 2024", svg)

    def test_empty_calendar_and_naive_timestamp_rejected(self) -> None:
        with self.assertRaises(gc.DataValidationError):
            gc.render_svg("13msrajput", gc.ContributionCalendar((), 0), gc.compute_stats(gc.ContributionCalendar((), 0)), NOW)
        calendar = full_calendar()
        with self.assertRaises(ValueError):
            gc.render_svg("13msrajput", calendar, gc.compute_stats(calendar), dt.datetime(2026, 12, 20))
        with self.assertRaises(ValueError):
            gc.render_svg('x"><script>', calendar, gc.compute_stats(calendar), NOW)

    def test_palette_is_used(self) -> None:
        for color in ("#0D1117", "#161B22", "#3FB950", "#56D364", "#E6EDF3", "#8B949E", "#30363D", "#0E4429", "#006D32", "#26A641", "#39D353"):
            self.assertIn(color, self.svg)

    def test_shade_darkens_channels(self) -> None:
        self.assertEqual(gc.shade("#39D353", 1.0), "#39D353")
        self.assertEqual(gc.shade("#FFFFFF", 0.5), "#808080")
        self.assertEqual(gc.shade("#000000", 0.5), "#000000")

    def test_no_text_is_clipped_or_leaves_its_box(self) -> None:
        for element in self.root.iter(SVG_NS + "text"):
            if element.get("transform"):
                continue
            left, right = text_extent(element)
            self.assertGreaterEqual(left, 0, element.text)
            self.assertLessEqual(right, gc.CANVAS_W, element.text)
            if float(element.get("x")) >= gc.STATS_X:
                if element.get("y") and element.get("text-anchor") != "end":
                    self.assertLessEqual(right, gc.STATS_X + gc.STATS_W - 16 + 0.5, element.text)

    def test_long_values_are_squeezed_not_overflowed(self) -> None:
        user = "a" * 39
        calendar = full_calendar({D(2026, 6, 1): gc.MAX_DAILY_COUNT, D(2026, 6, 2): gc.MAX_DAILY_COUNT, D(2026, 6, 3): gc.MAX_DAILY_COUNT})
        svg = gc.render_svg(user, calendar, gc.compute_stats(calendar), NOW)
        root = ET.fromstring(svg.encode())
        for element in root.iter(SVG_NS + "text"):
            if not element.get("transform"):
                left, right = text_extent(element)
                self.assertGreaterEqual(left, 0)
                self.assertLessEqual(right, gc.CANVAS_W)

    def test_graph_stays_inside_panel_and_clear_of_overlays(self) -> None:
        for weeks in (53, 54):
            proj = gc.plan_projection(weeks)
            max_h = gc.MAX_HEIGHT_RATIO * proj.size
            xs, ys = [], []
            for week in range(weeks):
                for row in range(7):
                    for z in (0.0, max_h):
                        for dw in (0, 1):
                            for dr in (0, 1):
                                x, y = proj.point(week + dw, row + dr, z)
                                xs.append(x)
                                ys.append(y)
            self.assertGreaterEqual(min(xs), gc.PANEL_X + 6)
            self.assertLessEqual(max(xs), gc.PANEL_X + gc.PANEL_W - 6)
            self.assertGreaterEqual(min(ys), gc.PANEL_Y + 6)
            title = (gc.PANEL_X + gc.PANEL_W - gc.PANEL_PAD - 250, gc.PANEL_Y + 14, gc.PANEL_X + gc.PANEL_W - gc.PANEL_PAD, gc.PANEL_Y + 82)
            legend = (gc.PANEL_X + gc.PANEL_PAD, gc.PANEL_Y + gc.PANEL_H - 30, gc.PANEL_X + gc.PANEL_PAD + 150, gc.PANEL_Y + gc.PANEL_H)
            for box in (title, legend):
                hits = [(x, y) for x, y in zip(xs, ys) if box[0] - 4 <= x <= box[2] + 4 and box[1] - 4 <= y <= box[3] + 4]
                self.assertEqual(hits, [], f"graph overlaps overlay {box} for {weeks} weeks")
            # Rotated month labels (about 30px long, 14px tall) must stay inside the panel.
            for x, y in [proj.point(c, 7) for c in range(weeks - 2)]:
                self.assertLessEqual(x + 16 + 30, gc.PANEL_X + gc.PANEL_W - 4)
                self.assertLessEqual(y + 14 + 22, gc.PANEL_Y + gc.PANEL_H - 4)

    def test_month_labels_follow_calendar(self) -> None:
        labels = [t.text for t in self.root.iter(SVG_NS + "text") if t.get("transform")]
        self.assertEqual(labels, ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])

    def test_text_contrast_meets_wcag_aa(self) -> None:
        def luminance(color: str) -> float:
            channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
            lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

        def ratio(a: str, b: str) -> float:
            hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
            return (hi + 0.05) / (lo + 0.05)

        for fg in (gc.COLOR_TEXT, gc.COLOR_MUTED, gc.COLOR_GREEN):
            for bg in (gc.COLOR_BG, gc.COLOR_CARD):
                self.assertGreaterEqual(ratio(fg, bg), 4.5, (fg, bg))


class EscapingTests(unittest.TestCase):
    def test_esc_neutralises_markup(self) -> None:
        raw = '<script>alert("x")</script> & \'q\''
        escaped = gc.esc(raw)
        for fragment in ("<", ">", '"', "'"):
            self.assertNotIn(fragment, escaped)
        self.assertEqual(ET.fromstring(f"<a>{escaped}</a>").text, raw)

    def test_hostile_text_in_cards_stays_inert(self) -> None:
        hostile = '</text><script>alert(1)</script><text x="&'
        elements = "".join(gc._stat_card(0, hostile, hostile, hostile, hostile))
        root = ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{elements}</svg>')
        self.assertEqual([e.tag for e in root.iter() if "script" in e.tag], [])
        self.assertIn(hostile, "".join(root.itertext()))

    def test_annotation_escape_prevents_log_injection(self) -> None:
        escaped = gc._annotation_escape("bad\n::error::pwned\r%")
        self.assertNotIn("\n", escaped)
        self.assertNotIn("\r", escaped)
        self.assertIn("%0A", escaped)
        self.assertLessEqual(len(gc._annotation_escape("x" * 1000)), 300)


class SvgValidationTests(unittest.TestCase):
    def wrap(self, inner: str, attrs: str = "") -> str:
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"{attrs}>{inner}</svg>'

    def test_generated_svg_is_accepted(self) -> None:
        gc.validate_svg(render({D(2026, 6, 1): 3}))

    def test_rejects_unsafe_or_malformed_documents(self) -> None:
        cases = {
            "script": self.wrap("<script>alert(1)</script>"),
            "foreignObject": self.wrap("<foreignObject/>"),
            "image": self.wrap('<image href="https://evil.example/x.png"/>'),
            "use": self.wrap('<use href="#a"/>'),
            "onload": self.wrap("<rect/>", ' onload="alert(1)"'),
            "href attr": self.wrap('<text href="javascript:alert(1)">x</text>'),
            "xlink href": self.wrap('<text xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="http://x">x</text>'),
            "css url": self.wrap("<style>.a{fill:url(http://evil.example/x)}</style>"),
            "css import": self.wrap("<style>@import 'x.css';</style>"),
            "style attr url": self.wrap('<rect style="fill:url(#a)"/>'),
            "doctype": '<!DOCTYPE svg [<!ENTITY x "y">]>' + self.wrap("<text>&x;</text>"),
            "entity only": '<!ENTITY x "y">' + self.wrap(""),
            "not xml": "<svg><rect></svg>",
            "wrong root": '<html xmlns="http://www.w3.org/1999/xhtml"/>',
            "foreign namespace": self.wrap('<div xmlns="http://www.w3.org/1999/xhtml"/>'),
            "no viewBox": '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
            "empty": "",
            "oversized": self.wrap("x" * (gc.MAX_SVG_CHARS + 1)),
        }
        for name, svg in cases.items():
            with self.subTest(name), self.assertRaises(gc.SvgValidationError):
                gc.validate_svg(svg)

    def test_generated_svg_has_no_external_or_executable_content(self) -> None:
        svg = render({D(2026, 6, 1): 3})
        for needle in ("<script", "http://", "https://", "href", "javascript:", "onload", "<image", "<foreignObject", "url("):
            if needle == "http://":
                self.assertEqual(svg.count("http://"), 1)  # only the xmlns declaration
                continue
            self.assertNotIn(needle, svg)


# --------------------------------------------------------------------------- #
# Files, orchestration and CLI
# --------------------------------------------------------------------------- #


class FileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.out = self.dir / "assets" / "contributions-3d.svg"

    def leftovers(self) -> list[str]:
        return [p.name for p in self.out.parent.iterdir() if p.name != self.out.name] if self.out.parent.exists() else []

    def test_atomic_write_creates_parent_and_file(self) -> None:
        gc.atomic_write_text(self.out, "hello\n")
        self.assertEqual(self.out.read_text(encoding="utf-8"), "hello\n")
        self.assertEqual(self.leftovers(), [])

    def test_atomic_write_uses_lf_line_endings(self) -> None:
        gc.atomic_write_text(self.out, "a\nb\n")
        self.assertEqual(self.out.read_bytes(), b"a\nb\n")

    def test_failed_replace_keeps_original_and_removes_temp(self) -> None:
        gc.atomic_write_text(self.out, "original")
        with mock.patch.object(gc.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                gc.atomic_write_text(self.out, "new")
        self.assertEqual(self.out.read_text(encoding="utf-8"), "original")
        self.assertEqual(self.leftovers(), [])

    def test_failed_write_keeps_original_and_removes_temp(self) -> None:
        gc.atomic_write_text(self.out, "original")
        with mock.patch.object(gc.os, "fsync", side_effect=OSError("io")):
            with self.assertRaises(OSError):
                gc.atomic_write_text(self.out, "new")
        self.assertEqual(self.out.read_text(encoding="utf-8"), "original")
        self.assertEqual(self.leftovers(), [])

    def test_write_if_changed_skips_identical_and_timestamp_only_changes(self) -> None:
        calendar = full_calendar({D(2026, 6, 1): 4})
        stats = gc.compute_stats(calendar)
        first = gc.render_svg("13msrajput", calendar, stats, NOW)
        later = gc.render_svg("13msrajput", calendar, stats, NOW + dt.timedelta(hours=7))
        self.assertEqual(gc.write_if_changed(self.out, first), "updated")
        self.assertEqual(gc.write_if_changed(self.out, first), "unchanged")
        self.assertEqual(gc.write_if_changed(self.out, later), "unchanged")
        self.assertEqual(self.out.read_text(encoding="utf-8"), first)

    def test_write_if_changed_writes_real_changes(self) -> None:
        a = render({D(2026, 6, 1): 4})
        b = render({D(2026, 6, 1): 5})
        gc.write_if_changed(self.out, a)
        self.assertEqual(gc.write_if_changed(self.out, b), "updated")
        self.assertEqual(self.out.read_text(encoding="utf-8"), b)

    def test_unreadable_existing_file_is_replaced(self) -> None:
        self.out.parent.mkdir(parents=True)
        self.out.write_bytes(b"\xff\xfe not utf-8")
        self.assertEqual(gc.write_if_changed(self.out, render()), "updated")


class GenerateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name) / "assets" / "contributions-3d.svg"
        self.good = make_page(window_counts(TODAY, {D(2026, 6, 1): 12, D(2026, 12, 20): 1}))

    def run_generate(self, markup: str, **kwargs: object) -> str:
        return gc.generate("13msrajput", self.out, today=TODAY, now=NOW, fetch=lambda user: markup, **kwargs)  # type: ignore[arg-type]

    def test_end_to_end_creates_valid_svg(self) -> None:
        self.assertEqual(self.run_generate(self.good), "updated")
        svg = self.out.read_text(encoding="utf-8")
        gc.validate_svg(svg)
        self.assertIn("13", svg)
        self.assertEqual(self.run_generate(self.good), "unchanged")

    def test_each_kind_of_bad_data_preserves_previous_svg(self) -> None:
        self.run_generate(self.good)
        before = self.out.read_bytes()
        gapped = window_counts(TODAY)
        del gapped[D(2026, 3, 3)]
        bad_inputs = {
            "empty": "",
            "garbage": "<html>rate limited</html>",
            "gap": make_page(gapped),
            "wrong total": make_page(window_counts(TODAY, {D(2026, 6, 1): 12}), total=99),
            "stale": make_page(window_counts(TODAY - dt.timedelta(days=30))),
        }
        for name, markup in bad_inputs.items():
            with self.subTest(name), self.assertRaises(gc.ContributionError):
                self.run_generate(markup)
            self.assertEqual(self.out.read_bytes(), before, name)
        self.assertEqual([p.name for p in self.out.parent.iterdir()], [self.out.name])

    def test_fetch_failure_preserves_previous_svg(self) -> None:
        self.run_generate(self.good)
        before = self.out.read_bytes()

        def failing(user: str) -> str:
            raise gc.FetchError("network down")

        with self.assertRaises(gc.FetchError):
            gc.generate("13msrajput", self.out, today=TODAY, now=NOW, fetch=failing)
        self.assertEqual(self.out.read_bytes(), before)

    def test_invalid_svg_is_never_written(self) -> None:
        with mock.patch.object(gc, "render_svg", return_value="<svg><script/></svg>"):
            with self.assertRaises(gc.SvgValidationError):
                self.run_generate(self.good)
        self.assertFalse(self.out.exists())

    def test_invalid_username_rejected_before_any_fetch(self) -> None:
        fetch = mock.Mock()
        with self.assertRaises(ValueError):
            gc.generate("bad user", self.out, fetch=fetch)
        fetch.assert_not_called()

    def test_end_to_end_with_scripted_network_retry(self) -> None:
        opener = ScriptedOpener(http_error(503), FakeResponse(self.good))
        sleeps: list[float] = []
        fetch = lambda user: gc.fetch_contribution_html(user, opener=opener, sleep=sleeps.append)  # noqa: E731
        result = gc.generate("13msrajput", self.out, today=TODAY, now=NOW, fetch=fetch)
        self.assertEqual((result, sleeps, opener.calls), ("updated", [2.0], 2))


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.out = self.dir / "out.svg"
        self.html = self.dir / "page.html"
        self.html.write_text(make_page(window_counts(TODAY, {D(2026, 6, 1): 2})), encoding="utf-8")

    def run_main(self, *args: str) -> int:
        with mock.patch.dict(gc.os.environ, {"GITHUB_ACTIONS": ""}), mock.patch.object(gc, "configure_logging"):
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                return gc.main(list(args))

    def test_success_with_saved_page(self) -> None:
        code = self.run_main("--user", "13msrajput", "--output", str(self.out), "--input-html", str(self.html), "--today", "2026-12-20")
        self.assertEqual(code, 0)
        self.assertEqual(self.run_main("--validate", str(self.out)), 0)

    def test_bad_username_returns_usage_error(self) -> None:
        self.assertEqual(self.run_main("--user", "bad user", "--output", str(self.out), "--input-html", str(self.html)), 2)
        self.assertFalse(self.out.exists())

    def test_bad_page_returns_failure_and_preserves_output(self) -> None:
        self.out.write_text("previous", encoding="utf-8")
        self.html.write_text("<html>nope</html>", encoding="utf-8")
        code = self.run_main("--user", "13msrajput", "--output", str(self.out), "--input-html", str(self.html), "--today", "2026-12-20")
        self.assertEqual(code, 1)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "previous")

    def test_validate_flags_bad_svg(self) -> None:
        self.out.write_text("<svg><script/></svg>", encoding="utf-8")
        self.assertEqual(self.run_main("--validate", str(self.out)), 1)
        self.assertEqual(self.run_main("--validate", str(self.dir / "missing.svg")), 1)

    def test_github_actions_annotation_is_emitted_on_failure(self) -> None:
        self.html.write_text("junk", encoding="utf-8")
        buffer = io.StringIO()
        with mock.patch.dict(gc.os.environ, {"GITHUB_ACTIONS": "true"}), mock.patch("sys.stdout", buffer), mock.patch.object(gc, "configure_logging"):
            code = gc.main(["--user", "13msrajput", "--output", str(self.out), "--input-html", str(self.html)])
        self.assertEqual(code, 1)
        self.assertTrue(buffer.getvalue().startswith("::error title="))


if __name__ == "__main__":
    unittest.main()
