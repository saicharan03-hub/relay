from datetime import datetime as D

import pytest

from app.cron import CronError, next_after, validate


def test_every_15_minutes():
    assert next_after("*/15 * * * *", D(2026, 11, 14, 0, 7)) == D(2026, 11, 14, 0, 15)
    assert next_after("*/15 * * * *", D(2026, 11, 14, 0, 45)) == D(2026, 11, 14, 1, 0)


def test_strictly_after_even_when_now_matches():
    assert next_after("30 9 * * *", D(2026, 11, 14, 9, 30, 0)) == D(2026, 11, 15, 9, 30)


def test_weekdays_skip_the_weekend():
    # 2026-11-14 is a Saturday -> next weekday 09:00 is Monday the 16th
    assert next_after("0 9 * * 1-5", D(2026, 11, 14, 10, 0)) == D(2026, 11, 16, 9, 0)


def test_leap_day_and_month_rollover():
    assert next_after("0 0 29 2 *", D(2026, 11, 14)) == D(2028, 2, 29)
    assert next_after("0 0 1 1 *", D(2026, 11, 14)) == D(2027, 1, 1)


def test_dom_and_dow_both_restricted_means_either():
    # the 1st of the month OR any Sunday: Sunday 15 Nov comes first
    assert next_after("30 2 1 * 0", D(2026, 11, 14)) == D(2026, 11, 15, 2, 30)


def test_lists_ranges_steps_and_sunday_as_7():
    assert next_after("5,35 8-9 * * *", D(2026, 11, 14, 8, 6)) == D(2026, 11, 14, 8, 35)
    assert next_after("0 0 * * 7", D(2026, 11, 14)) == D(2026, 11, 15)
    assert next_after("10/20 * * * *", D(2026, 11, 14, 0, 0)) == D(2026, 11, 14, 0, 10)


@pytest.mark.parametrize("bad", ["", "* * * *", "61 * * * *", "* 24 * * *", "* * 0 * *", "* * * 13 *", "a * * * *", "*/0 * * * *", "5-2 * * * *", "0 0 31 2 *"])
def test_bad_expressions_are_rejected(bad):
    with pytest.raises(CronError):
        validate(bad)
