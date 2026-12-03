"""Tests for the mains water temperature table and its interpolation."""

from __future__ import annotations

from datetime import date

import pytest
from tankwise_model import water
from tankwise_model.water import (
    MAINS_WATER_TEMPERATURES,
    REGION_MAINLAND,
    REGIONS,
    mains_water_temperature,
    monthly_mains_temperature,
)


def test_there_is_no_default_region() -> None:
    """The region is chosen at setup; without one the generic table is used."""
    assert not hasattr(water, "DEFAULT_REGION")
    assert REGION_MAINLAND in REGIONS
    assert monthly_mains_temperature(None, 1) == 6


def test_every_region_has_twelve_months() -> None:
    for table in MAINS_WATER_TEMPERATURES.values():
        assert len(table) == 12


def test_monthly_values() -> None:
    assert monthly_mains_temperature(REGION_MAINLAND, 1) == 6
    assert monthly_mains_temperature(REGION_MAINLAND, 7) == 20
    assert monthly_mains_temperature("atlantis", 1) == 6  # mainland fallback


@pytest.mark.parametrize("month", [0, 13, -1])
def test_invalid_month(month: int) -> None:
    with pytest.raises(ValueError):
        monthly_mains_temperature(REGION_MAINLAND, month)


def test_middle_of_month_is_the_table_value() -> None:
    # November has 30 days: its middle is between the 15th and the 16th.
    assert mains_water_temperature(REGION_MAINLAND, date(2026, 8, 16)) == 19
    value = mains_water_temperature(REGION_MAINLAND, date(2026, 11, 15))
    assert value == pytest.approx(9.0, abs=0.1)


def test_interpolation_between_months() -> None:
    """November (9 °C) to December (7 °C): the 1st of December is ~8 °C."""
    value = mains_water_temperature(REGION_MAINLAND, date(2026, 12, 1))
    assert 7.9 < value < 8.1
    nov_20 = mains_water_temperature(REGION_MAINLAND, date(2026, 11, 20))
    assert 8.6 < nov_20 < 9.0


def test_interpolation_across_the_new_year() -> None:
    """December (7 °C) to January (6 °C)."""
    dec_31 = mains_water_temperature(REGION_MAINLAND, date(2026, 12, 31))
    jan_1 = mains_water_temperature(REGION_MAINLAND, date(2027, 1, 1))
    assert 6.4 < jan_1 < dec_31 < 6.6


def test_interpolation_is_continuous_over_a_year() -> None:
    day = date(2026, 1, 1)
    previous = mains_water_temperature(REGION_MAINLAND, day)
    for offset in range(1, 366):
        current = mains_water_temperature(
            REGION_MAINLAND, date.fromordinal(day.toordinal() + offset)
        )
        assert abs(current - previous) < 0.2
        previous = current
