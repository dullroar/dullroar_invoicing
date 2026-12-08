"""Propose the period of the next invoice of a client.

The cadence of the client selects the rule (`monthly` or `pay_periods`).
`today` is always an argument. This module never reads the clock.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from dullroar_invoicing import settings, store
from dullroar_invoicing.model import Client, PayPeriod

PAY_PERIODS_FILE = "pay_periods.csv"
PERIOD_DAYS = 14
PAY_DATE_DELAY_DAYS = 13

_PERIOD = timedelta(days=PERIOD_DAYS)
_PAY_DELAY = timedelta(days=PAY_DATE_DELAY_DAYS)
_DAY = timedelta(days=1)


class PeriodError(Exception):
    """The period cannot be proposed. The message tells the cause."""


@dataclass(frozen=True)
class Proposal:
    """The proposed period. `expected_pay_date` is only for the `pay_periods` cadence."""

    start: date
    end: date
    expected_pay_date: date | None = None


def load_pay_periods(data_root: str | os.PathLike[str]) -> list[PayPeriod]:
    """Read `pay_periods.csv` of the data root. The result is sorted by start date."""
    path = Path(data_root) / settings.INVOICING_DIR / PAY_PERIODS_FILE
    periods = []
    for row in store.read_rows(path, settings.PAY_PERIODS_HEADER):
        try:
            periods.append(
                PayPeriod(
                    period_start=date.fromisoformat(row["period_start"]),
                    period_end=date.fromisoformat(row["period_end"]),
                    pay_date=date.fromisoformat(row["pay_date"]),
                )
            )
        except ValueError as error:
            raise PeriodError(f"{path}: bad date in row {row}: {error}") from error
    return sorted(periods, key=lambda period: period.period_start)


def schedule_end(pay_periods: Iterable[PayPeriod]) -> date | None:
    """Return the last day that the schedule covers. Return None for an empty schedule."""
    return max((period.period_end for period in pay_periods), default=None)


def _month_end(day: date) -> date:
    if day.month == 12:
        return date(day.year, 12, 31)
    return date(day.year, day.month + 1, 1) - _DAY


def _extrapolated(start: date) -> PayPeriod:
    end = start + _PERIOD - _DAY
    return PayPeriod(period_start=start, period_end=end, pay_date=end + _PAY_DELAY)


def period_for(anchor: date, pay_periods: Sequence[PayPeriod]) -> PayPeriod:
    """Return the pay period that contains `anchor`.

    A date after the last row gets an extrapolated 14-day period that continues
    the schedule (pay date = end + 13 days). A date before the first row gets
    the same rule in the other direction.
    """
    if not pay_periods:
        raise PeriodError("pay_periods.csv has no rows; add the pay schedule")
    for period in pay_periods:
        if period.period_start <= anchor <= period.period_end:
            return period
    first = min(pay_periods, key=lambda period: period.period_start)
    last = max(pay_periods, key=lambda period: period.period_end)
    if anchor > last.period_end:
        first_new = last.period_end + _DAY
        steps = (anchor - first_new).days // PERIOD_DAYS
        return _extrapolated(first_new + steps * _PERIOD)
    if anchor < first.period_start:
        steps = -((anchor - first.period_start).days // PERIOD_DAYS)
        return _extrapolated(first.period_start - steps * _PERIOD)
    raise PeriodError(f"pay_periods.csv has a gap: no period contains {anchor.isoformat()}")


def propose_period(
    client: Client,
    unbilled_dates: Iterable[date],
    today: date,
    pay_periods: Sequence[PayPeriod] = (),
) -> Proposal:
    """Propose the period of the next invoice of `client`.

    The anchor is the earliest unbilled date. If there is none, the anchor is `today`.
    The period never ends after `today`, unless the full period is in the future.
    """
    anchor = min(unbilled_dates, default=today)
    if client.cadence == "monthly":
        start = anchor.replace(day=1)
        end = _month_end(anchor)
        pay_date = None
    elif client.cadence == "pay_periods":
        period = period_for(anchor, pay_periods)
        start, end, pay_date = period.period_start, period.period_end, period.pay_date
    else:
        raise PeriodError(f"client {client.key}: unknown cadence {client.cadence!r}")
    if start <= today < end:
        end = today
    return Proposal(start=start, end=end, expected_pay_date=pay_date)
