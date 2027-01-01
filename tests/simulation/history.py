"""Load a history export (tools/export_history.py) as replay series."""

from __future__ import annotations

import calendar
import csv
from dataclasses import dataclass
from datetime import date, datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from custom_components.tankwise_heater.inputs import (
    InputError,
    parse_bool,
    parse_measurement,
    parse_numeric,
    parse_text,
)
from custom_components.tankwise_heater.model.replay import (
    ROLE_AMBIENT,
    ROLE_ENERGY,
    ROLE_HOT_WATER_FLOW,
    ROLE_HOT_WATER_VOLUME,
    ROLE_MANUAL_MODE,
    ROLE_OCCUPANCY,
    ROLE_OUTLET_TEMPERATURE,
    ROLE_POWER,
    ROLE_REGULATOR,
    ROLE_REGULATOR_MODE,
    ROLE_REGULATOR_OUTPUT,
    ROLE_REGULATOR_RESTART_REASON,
    ROLE_REGULATOR_UPTIME,
    ROLE_TEMPERATURE,
    ROLE_WORKDAY,
    StateChange,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"

# Mains water temperature (°C) of the installation the exports were recorded at,
# January to December. The replays are checked against what was measured there, so
# they use these values rather than one of the regional tables.
RECORDED_MAINS: tuple[float, ...] = (11, 11, 12, 13, 15, 18, 21, 22, 20, 17, 14, 12)


def recorded_mains_temperature(day: date) -> float:
    """Mains water temperature of the recorded installation on a day.

    Each monthly value is taken at the middle of its month, linear in between.
    """

    def middle(year: int, month: int) -> float:
        days = calendar.monthrange(year, month)[1]
        return date(year, month, 1).toordinal() + (days - 1) / 2

    def shift(year: int, month: int, step: int) -> tuple[int, int]:
        index = year * 12 + month - 1 + step
        return index // 12, index % 12 + 1

    here = (day.year, day.month)
    before, after = (
        (here, shift(*here, 1))
        if day.toordinal() >= middle(*here)
        else (shift(*here, -1), here)
    )
    start, end = middle(*before), middle(*after)
    low, high = RECORDED_MAINS[before[1] - 1], RECORDED_MAINS[after[1] - 1]
    return float(low + (high - low) * (day.toordinal() - start) / (end - start))

# Export role -> how its states are read.
MEASUREMENTS = {
    ROLE_TEMPERATURE: "temperature",
    ROLE_AMBIENT: "temperature",
    ROLE_POWER: "power",
    ROLE_ENERGY: "energy",
    ROLE_HOT_WATER_VOLUME: "volume",
    ROLE_HOT_WATER_FLOW: "flow",
    ROLE_OUTLET_TEMPERATURE: "temperature",
}
BOOLEANS = (ROLE_MANUAL_MODE, ROLE_OCCUPANCY, ROLE_WORKDAY, ROLE_REGULATOR_OUTPUT)
NUMBERS = (ROLE_REGULATOR, ROLE_REGULATOR_UPTIME)
TEXTS = (ROLE_REGULATOR_MODE, ROLE_REGULATOR_RESTART_REASON)


@dataclass(frozen=True, slots=True)
class History:
    """A loaded export."""

    folder: Path
    tz: ZoneInfo
    series: dict[str, list[StateChange]]
    manifest: dict


def find_export(*, min_days: int = 0, roles: tuple[str, ...] = ()) -> Path | None:
    """Return the most recent export folder in tests/fixtures, if any.

    ``min_days``: only exports of at least that many days; ``roles``: only
    exports with those roles (e.g. the hot water meter).
    """
    for manifest_path in sorted(FIXTURES.glob("history_*/manifest.json"), reverse=True):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        days = (
            date.fromisoformat(manifest["end"]) - date.fromisoformat(manifest["start"])
        ).days + 1
        if days >= min_days and all(role in manifest["roles"] for role in roles):
            return manifest_path.parent
    return None


def load(folder: Path) -> History:
    """Read the CSV files of the roles the tank and demand models use."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    series: dict[str, list[StateChange]] = {}
    for role, info in manifest["roles"].items():
        if role not in (*MEASUREMENTS, *BOOLEANS, *NUMBERS, *TEXTS):
            continue
        path = folder / f"{role}.csv"
        if not path.exists():
            continue
        changes = []
        with path.open(encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                state = row["state"]
                value: float | bool | None
                try:
                    if role in MEASUREMENTS:
                        value = parse_measurement(
                            state, info["unit"], MEASUREMENTS[role]
                        )
                    elif role in BOOLEANS:
                        value = parse_bool(state)
                    elif role in TEXTS:
                        value = parse_text(state)
                    else:
                        value = parse_numeric(state)
                except InputError:
                    value = None
                changes.append(
                    StateChange(datetime.fromisoformat(row["last_changed"]), value)
                )
        series[role] = changes
    return History(folder, ZoneInfo(manifest["time_zone"]), series, manifest)
