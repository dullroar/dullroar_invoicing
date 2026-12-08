"""Tests of `periods.py`. `today` is always injected."""

from datetime import date

import pytest

from dullroar_invoicing import periods
from dullroar_invoicing.model import Client, PayPeriod
from dullroar_invoicing.periods import PeriodError, Proposal, propose_period


def _client(key: str, cadence: str) -> Client:
    return Client(
        key=key,
        name="Example Client",
        cadence=cadence,
        layout="direct",
        pdf_folder="Example",
        file_label="EX",
        for_line="Work.",
    )


ACME = _client("acme", "monthly")
BETA = _client("beta", "pay_periods")


@pytest.fixture
def schedule(data_root):
    return periods.load_pay_periods(data_root)


def test_load_pay_periods(schedule):
    assert len(schedule) == 26
    assert schedule[0] == PayPeriod(date(2025, 12, 14), date(2025, 12, 27), date(2026, 1, 3))
    assert schedule[-1] == PayPeriod(date(2026, 11, 29), date(2026, 12, 12), date(2026, 12, 19))


def test_load_pay_periods_bad_date(data_root):
    path = data_root / "Invoicing" / "pay_periods.csv"
    path.write_text("period_start,period_end,pay_date\n2026-01-01,nonsense,2026-01-20\n")
    with pytest.raises(PeriodError, match="pay_periods.csv"):
        periods.load_pay_periods(data_root)


def test_schedule_end(schedule):
    assert periods.schedule_end(schedule) == date(2026, 12, 12)
    assert periods.schedule_end([]) is None


def test_monthly_previous_month_is_whole_month(today):
    unbilled = [date(2026, 11, 3), date(2026, 10, 12), date(2026, 10, 30)]
    assert propose_period(ACME, unbilled, today) == Proposal(date(2026, 10, 1), date(2026, 10, 31))


def test_monthly_current_month_ends_today(today):
    unbilled = [date(2026, 11, 20), date(2026, 11, 3)]
    assert propose_period(ACME, unbilled, today) == Proposal(date(2026, 11, 1), today)


def test_monthly_on_last_day_of_month():
    proposal = propose_period(ACME, [date(2026, 11, 3)], date(2026, 11, 30))
    assert proposal == Proposal(date(2026, 11, 1), date(2026, 11, 30))


def test_monthly_december_and_leap_february():
    proposal = propose_period(ACME, [date(2026, 12, 9)], date(2027, 1, 4))
    assert proposal == Proposal(date(2026, 12, 1), date(2026, 12, 31))
    proposal = propose_period(ACME, [date(2028, 2, 9)], date(2028, 3, 4))
    assert proposal == Proposal(date(2028, 2, 1), date(2028, 2, 29))


def test_monthly_no_unbilled_anchor_is_today(today):
    assert propose_period(ACME, [], today) == Proposal(date(2026, 11, 1), today)


def test_monthly_has_no_pay_date(today, schedule):
    assert propose_period(ACME, [date(2026, 10, 5)], today, schedule).expected_pay_date is None


def test_pay_periods_middle_of_period(today, schedule):
    proposal = propose_period(BETA, [date(2026, 11, 16), date(2026, 11, 23)], today, schedule)
    assert proposal == Proposal(date(2026, 11, 15), date(2026, 11, 25), date(2026, 12, 5))


def test_pay_periods_earlier_period_is_whole_period(today, schedule):
    proposal = propose_period(BETA, [date(2026, 11, 16), date(2026, 11, 2)], today, schedule)
    assert proposal == Proposal(date(2026, 11, 1), date(2026, 11, 14), date(2026, 11, 21))


def test_pay_periods_no_unbilled_anchor_is_today(today, schedule):
    proposal = propose_period(BETA, [], today, schedule)
    assert proposal == Proposal(date(2026, 11, 15), date(2026, 11, 25), date(2026, 12, 5))


def test_pay_periods_accepts_any_iterable(today, schedule):
    proposal = propose_period(BETA, iter([date(2026, 11, 16)]), today, schedule)
    assert proposal.start == date(2026, 11, 15)


def test_pay_periods_2027_is_extrapolated(schedule):
    # The schedule ends 2026-12-12. The next periods start 12-13, 12-27, 2027-01-10.
    proposal = propose_period(BETA, [date(2027, 1, 12)], date(2027, 2, 1), schedule)
    assert proposal == Proposal(date(2027, 1, 10), date(2027, 1, 23), date(2027, 2, 5))


def test_pay_periods_first_extrapolated_period(schedule):
    proposal = propose_period(BETA, [date(2026, 12, 13)], date(2026, 12, 20), schedule)
    assert proposal == Proposal(date(2026, 12, 13), date(2026, 12, 20), date(2027, 1, 8))
    proposal = propose_period(BETA, [date(2026, 12, 26)], date(2027, 1, 4), schedule)
    assert proposal == Proposal(date(2026, 12, 13), date(2026, 12, 26), date(2027, 1, 8))


def test_pay_periods_extrapolated_today_as_anchor(schedule):
    proposal = propose_period(BETA, [], date(2027, 1, 4), schedule)
    assert proposal == Proposal(date(2026, 12, 27), date(2027, 1, 4), date(2027, 1, 22))


def test_pay_periods_before_the_schedule(schedule):
    proposal = propose_period(BETA, [date(2025, 12, 13)], date(2026, 1, 5), schedule)
    assert proposal == Proposal(date(2025, 11, 30), date(2025, 12, 13), date(2025, 12, 26))
    assert periods.period_for(date(2025, 11, 30), schedule).period_start == date(2025, 11, 30)
    assert periods.period_for(date(2025, 11, 29), schedule).period_start == date(2025, 11, 16)


def test_pay_periods_empty_schedule(today):
    with pytest.raises(PeriodError, match="no rows"):
        propose_period(BETA, [date(2026, 11, 16)], today, [])


def test_pay_periods_gap_in_schedule(today):
    schedule = [
        PayPeriod(date(2026, 10, 4), date(2026, 10, 17), date(2026, 10, 30)),
        PayPeriod(date(2026, 11, 15), date(2026, 11, 28), date(2026, 12, 11)),
    ]
    with pytest.raises(PeriodError, match="gap"):
        propose_period(BETA, [date(2026, 11, 2)], today, schedule)


def test_unknown_cadence(today):
    with pytest.raises(PeriodError, match="cadence"):
        propose_period(_client("x", "weekly"), [], today)
