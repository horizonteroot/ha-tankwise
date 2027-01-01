"""An installation of 0.16.x loads unchanged: no migration and nothing lost.

``tests/fixtures/compat_0_16_2``, ``compat_0_16_3`` and ``compat_0_16_4``
hold a config entry with every input and an appointment, the store it saved
(a model learned from the anonymised history export of 28/11 - 1/12: draws,
cut-offs, outlet calibration, energy balance, demand profile) and its entity
and service names, written by 0.16.2, 0.16.3 and 0.16.4 with
``TANKWISE_WRITE_COMPAT=<folder>``. The current code must load them without a
migration and keep everything they learned; the keys it adds (0.16.4: lower
bounds of k_use, the margin after shortages, the basis of the outlet k_use
samples) start empty. 0.16.5 only adds the Insufficient capacity sensor.

``compat_0_20_2`` is the same installation written by 0.20.2, the version
before 0.21.0: 0.21.0 stores what switches the heating element (a regulator,
as it always was) and adds the target temperature and actuator sensors.

``compat_0_22_0`` is that installation written by 0.22.0, the version before
0.23.0, and ``compat_0_22_0_immersion`` one with an immersion outlet probe,
a probe on the inlet pipe (the mains water temperature learned from its
draws), 20 cut-off samples and a learned heater power. 0.23.0 adds keys to
the stored tank (all empty in an old store), the guardian to the stored
controller, four entities and a service; nothing learned changes.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import os
from pathlib import Path
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater import const
from custom_components.tankwise_heater.const import (
    DOMAIN,
    FORMER_DOMAIN,
    STORAGE_VERSION,
)
from custom_components.tankwise_heater.model.demand import DemandModel
from custom_components.tankwise_heater.model.tank import TankModel

from .conftest import (
    entry_in_new_domain,
    names_in_new_domain,
    set_input_states,
    set_optional_states,
    store_in_new_domain,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"
RELEASES = (
    "compat_0_16_2",
    "compat_0_16_3",
    "compat_0_16_4",
    "compat_0_20_2",
    "compat_0_22_0",
    "compat_0_22_0_immersion",
)
RELEASES_0_22 = RELEASES[-2:]
# Entities added since (unique ID suffix): 0.16.5, the Insufficient capacity
# sensor; 0.17.0, the Coordination sensor; 0.21.0, the target temperature and
# the actuator.
NEW_IN_0_21 = ("target_temperature", "actuator")
# 0.23.0: the guardian (switch and binary sensor), the model accuracy and
# the button that resets the cut-off calibration.
NEW_IN_0_23 = (
    "guardian",
    "guardian_active",
    "model_accuracy",
    "reset_cutoff_calibration",
)
# 0.24.0: the boost switch.
NEW_IN_0_24 = ("boost_switch",)
NEW_IN_0_25_2 = ("model_temperature_error",)
# 0.26.0: the guests mode (switch, extra people, end) and the button
# that marks today as an atypical day.
NEW_IN_0_26 = (
    "guests",
    "guests_extra_people",
    "guests_until",
    "mark_today_atypical",
)
# 0.28.0: what the anti-legionella protection is doing (weekly cycle, home
# away, return cycle pending).
NEW_IN_0_28 = ("anti_legionella_status",)
# 0.31.0: the health of the tank probe (no data, repeated restarts).
NEW_IN_0_31 = ("probe_problem",)
# 0.33.0: the cost with a plain thermostat and the saving against it.
NEW_IN_0_33 = (
    "reference_cost_today",
    "reference_cost_month",
    "reference_savings_today",
    "reference_savings_month",
    "reference_savings_total",
)
NEW_ENTITIES = (
    "insufficient_capacity",
    "coordination",
    *NEW_IN_0_21,
    *NEW_IN_0_23,
    *NEW_IN_0_24,
    *NEW_IN_0_25_2,
    *NEW_IN_0_26,
    *NEW_IN_0_28,
    *NEW_IN_0_31,
    *NEW_IN_0_33,
)
NEW_ENTITIES_OF = {
    "compat_0_20_2": (
        *NEW_IN_0_21,
        *NEW_IN_0_23,
        *NEW_IN_0_24,
        *NEW_IN_0_25_2,
        *NEW_IN_0_26,
        *NEW_IN_0_28,
        *NEW_IN_0_31,
        *NEW_IN_0_33,
    ),
    **dict.fromkeys(
        RELEASES_0_22,
        (
            *NEW_IN_0_23,
            *NEW_IN_0_24,
            *NEW_IN_0_25_2,
            *NEW_IN_0_26,
            *NEW_IN_0_28,
            *NEW_IN_0_31,
            *NEW_IN_0_33,
        ),
    ),
}
NEW_SERVICES = [
    "mark_atypical_day",
    "reset_cutoff_calibration",
    "unmark_atypical_day",
]
# Config entry minor version each release saved.
MINOR_OF = {"compat_0_20_2": 4, **dict.fromkeys(RELEASES_0_22, 5)}
FIXTURE = FIXTURES / os.environ.get("TANKWISE_WRITE_COMPAT", RELEASES[-1])
NOW = datetime(2026, 12, 1, 20, 15, tzinfo=UTC)  # end of the export
# The end of the export each fixture was written from (0.16.4 replayed the
# export of 28/11 - 2/12).
NOW_OF = {
    "compat_0_16_4": datetime(2026, 12, 2, 21, 38, tzinfo=UTC),
    "compat_0_20_2": datetime(2026, 12, 2, 21, 38, tzinfo=UTC),
    "compat_0_22_0": datetime(2026, 12, 2, 21, 38, tzinfo=UTC),
    "compat_0_22_0_immersion": datetime(2026, 12, 2, 21, 38, tzinfo=UTC),
}
ENTRY_ID = "01KCOMPAT0164TANKWISE000000"
# Added to the stored tank by 0.16.4, with their values for an old store.
NEW_TANK_KEYS = {
    "outlet_usable_basis": 2,
    "usable_bounds": [],
    "margin": {"level": 0, "clean_uses": 0, "last_raise": None},
    "mixing": {"samples": [], "last_rejection": None},
    # 0.23.0: what the immersion outlet probe measures in each draw.
    "outlet_usable_tops": [],
    "purge_samples": [],
    "discarded_shortages": [],
    "accuracy": [],
    "last_draw_reconciliation": None,
    # 0.25.0: the two layers of a tank with a probe in the sheath and a meter.
    "accuracy_basis": 2,
    "cold_liters": None,
    "hot_source": None,
    "hot_anchored": None,
    # 0.27.0: the tank is uniform (the probe in the sheath tells the hot layer).
    "uniform": True,
}
# Added inside the stored meter check by 0.23.0 (the full charge under way).
NEW_METER_CHECK_KEYS = {"full", "full_checked", "liters_since_full", "volume"}

# Written again at every save from the live inputs (the time of the save, the
# last sample, the plan of this minute...): not learned state.
VOLATILE = {"saved", "control", "controller"}


def _read(name: str, release: str = RELEASES[-1]) -> Any:
    return json.loads((FIXTURES / release / name).read_text(encoding="utf-8"))


def _options() -> dict[str, Any]:
    from custom_components.tankwise_heater.const import DEFAULT_PARAMETERS

    return {
        **DEFAULT_PARAMETERS,
        "volume": 80,
        "rated_power": 1500,
        "water_region": "mainland",
        "probe_position": "sheath",
        "cutoff_temperature": 68.0,
        "energy_sensor": "sensor.heater_energy",
        "regulator_sensor": "sensor.diverter_pwm",
        "master_entity": "input_boolean.diverter_master",
        "occupancy_entity": "input_boolean.home_active",
        "injection_price_sensor": "sensor.injection_price",
        "grid_import_sensor": "sensor.grid_import_energy",
        "grid_export_sensor": "sensor.grid_export_energy",
        "export_power_sensor": "sensor.grid_export_power",
        "regulator_output_switch": "switch.diverter_output",
        "ambient_sensor": "sensor.boiler_room_temperature",
        "workday_entity": "binary_sensor.workday_sensor",
        "regulator_mode_entity": "select.diverter_mode",
        "regulator_active_modes": ["Auto", "Manual"],
        "regulator_uptime_sensor": "sensor.diverter_uptime",
        "regulator_restart_reason_sensor": "sensor.diverter_restart_reason",
        "hot_water_volume_sensor": "sensor.hot_water_meter_total",
        "hot_water_flow_sensor": "sensor.hot_water_meter_flow",
        "outlet_temperature_sensor": "sensor.hot_water_outlet_temperature",
        "maintenance_margin": 10,
        "appointments": [
            {
                "id": "e5f6a7b8",
                "name": "Evening",
                "time": "21:00",
                "days": ["mon", "tue", "wed", "thu", "fri"],
                "liters": 60.0,
                "enabled": True,
                "duration": 120,
            }
        ],
    }


async def _start(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="58.0")
    set_optional_states(hass)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _names(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return {
        "entities": sorted(
            [entity.entity_id, entity.unique_id, entity.platform] for entity in entities
        ),
        "devices": sorted(sorted(map(list, device.identifiers)) for device in devices),
        "services": sorted(hass.services.async_services_for_domain(DOMAIN)),
    }


@pytest.mark.skipif(
    not os.environ.get("TANKWISE_WRITE_COMPAT"), reason="writes the fixture"
)
async def test_write_the_fixture(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    entity_registry_enabled_by_default: None,
) -> None:
    """Run once with the released version to write ``compat_0_16_2``."""
    from custom_components.tankwise_heater.model.replay import replay
    from custom_components.tankwise_heater.model.tank import TankParams
    from custom_components.tankwise_heater.model.water import mains_water_temperature

    from ..simulation.history import find_export, load

    export = find_export(roles=("hot_water_volume", "outlet_temperature"))
    assert export is not None
    history = load(export)
    # The new water heater and the meter invalidated by hand on 28-29/11.
    tank_since = datetime(2026, 11, 28, 22, 24, 17, tzinfo=UTC)
    meter_invalid = [
        (
            datetime(2026, 11, 28, 21, 0, tzinfo=UTC),
            datetime(2026, 11, 29, 13, 22, tzinfo=UTC),
        )
    ]

    def params_at(moment: datetime) -> TankParams:
        day = moment.astimezone(history.tz).date()
        return TankParams(
            mains_temperature=mains_water_temperature("mainland", day),
            cutoff_temperature=68.0,
            probe_at_top=False,
        )

    def feed(sample, state, values) -> None:
        demand.update(
            sample.timestamp,
            available=state.available,
            occupied=values.get("occupancy")
            if isinstance(values.get("occupancy"), bool)
            else None,
            draws=model.consumptions,
            workday=values.get("workday")
            if isinstance(values.get("workday"), bool)
            else None,
            metered=sample.meter_configured and sample.hot_water_volume is not None,
        )

    # Twice, as an import after the outlet probe was calibrated: the second
    # one learns the energy balance with the calibration of the first.
    first = TankModel()
    replay(
        history.series,
        params_at,
        model=first,
        active_modes=("Auto", "Manual"),
        tank_since=tank_since,
        meter_invalid=meter_invalid,
    )
    model, demand = TankModel(), DemandModel(history.tz)
    model.outlet_calibration.samples = list(first.outlet_calibration.samples)
    replay(
        history.series,
        params_at,
        model=model,
        on_sample=feed,
        active_modes=("Auto", "Manual"),
        tank_since=tank_since,
        meter_invalid=meter_invalid,
    )
    assert model.outlet_calibration.calibrated
    freezer.move_to(NOW)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        entry_id=ENTRY_ID,
        unique_id="sensor.tank_temperature",
        version=_version()[0],
        minor_version=_version()[1],
        data=_data(),
        options=_options(),
    )
    await _start(hass, entry)
    coordinator = entry.runtime_data
    coordinator.model = TankModel.from_dict(model.as_dict(), volume_l=80.0)
    coordinator.demand = DemandModel.from_dict(demand.as_dict(), history.tz)
    await coordinator.async_save_now()
    stored = hass_storage[f"{DOMAIN}.{ENTRY_ID}"]
    FIXTURE.mkdir(exist_ok=True)
    payloads = {
        "config_entry.json": {
            "entry_id": entry.entry_id,
            "domain": entry.domain,
            "title": entry.title,
            "unique_id": entry.unique_id,
            "version": entry.version,
            "minor_version": entry.minor_version,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "store.json": stored,
        "names.json": _names(hass, entry),
    }
    for name, payload in payloads.items():
        (FIXTURE / name).write_text(
            json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )


def _version() -> tuple[int, int]:
    from custom_components.tankwise_heater.const import (
        CONFIG_ENTRY_MINOR_VERSION,
        CONFIG_ENTRY_VERSION,
    )

    return CONFIG_ENTRY_VERSION, CONFIG_ENTRY_MINOR_VERSION


def _data() -> dict[str, Any]:
    from .conftest import REQUIRED_INPUT

    return dict(REQUIRED_INPUT)


@pytest.mark.parametrize("release", RELEASES)
async def test_entry_and_store_of_0_16_load_unchanged(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    entity_registry_enabled_by_default: None,
    release: str,
) -> None:
    # The store, in place before Home Assistant starts.
    saved = _read("store.json", release)
    config = _read("config_entry.json", release)
    store_key = store_in_new_domain(
        hass_storage, json.loads(json.dumps(saved)), config["entry_id"]
    )
    freezer.move_to(NOW_OF.get(release, NOW))
    entry = entry_in_new_domain(config)
    await _start(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    # Only the minor version moves (0.17 stores the region of entries without
    # one; these have theirs): data and options are as they were saved, plus
    # what switches the heating element (0.21: a regulator, as it always was).
    assert (entry.version, entry.minor_version) == (config["version"], 5)
    assert config["minor_version"] == MINOR_OF.get(release, 3)
    assert dict(entry.data) == config["data"]
    assert (const.CONF_ACTUATOR_TYPE in config["options"]) == (release in RELEASES_0_22)
    assert dict(entry.options) == {
        **config["options"],
        const.CONF_ACTUATOR_TYPE: const.ACTUATOR_REGULATOR,
    }
    # ... so the orders still go to the same entities.
    assert entry.runtime_data.actuator_type == const.ACTUATOR_REGULATOR
    assert entry.runtime_data.control_switch == config["data"]["manual_mode_switch"]
    assert entry.runtime_data.heater_switch == config["data"]["heater_switch"]
    assert entry.options[const.CONF_WATER_REGION] == "mainland"
    # ... and every key of it is still one the code reads.
    known = {
        value
        for name, value in vars(const).items()
        if name.startswith("CONF_") and isinstance(value, str)
    } | {CONF_NAME}
    assert set(config["data"]) - known == set()
    assert set(config["options"]) - known == set()

    # The same store key and version, and every section read.
    assert saved["key"] == f"{FORMER_DOMAIN}.{config['entry_id']}"
    assert saved["version"] == STORAGE_VERSION
    coordinator = entry.runtime_data
    assert coordinator._unreadable == {}

    # What was learned is all there: each section reads back as it was saved,
    # with only the keys of 0.16.4 added (empty).
    data = saved["data"]
    reread = TankModel.from_dict(data["tank"], volume_l=80.0).as_dict()
    check = reread["meter_check"]
    assert set(check) - set(data["tank"]["meter_check"]) <= NEW_METER_CHECK_KEYS
    reread["meter_check"] = {key: check[key] for key in data["tank"]["meter_check"]}
    assert {key: reread[key] for key in data["tank"]} == data["tank"]
    assert {key: reread[key] for key in set(reread) - set(data["tank"])} == {
        key: value for key, value in NEW_TANK_KEYS.items() if key not in data["tank"]
    }
    demand = DemandModel.from_dict(data["demand"], coordinator.demand.tz)
    assert demand.as_dict() == data["demand"]
    model = coordinator.model
    tank = data["tank"]
    assert (
        model.as_dict()["consumptions"][: len(tank["consumptions"])]
        == (tank["consumptions"])
    )
    for key in (
        "loss_coefficient",
        "loss_windows",
        "cutoff_samples",
        "usable_samples",
        "outlet_calibration",
        "balance_samples",
        "stratification",
        "meter_invalid",
    ):
        if key in tank:
            assert model.as_dict()[key] == tank[key], key
    assert (
        coordinator.demand.as_dict()["observations"] == (data["demand"]["observations"])
    )

    # Saved again at once: the same sections, and only the live ones differ.
    await coordinator.async_save_now()
    again = hass_storage[store_key]
    assert again["version"] == saved["version"]
    assert again.get("minor_version") == saved.get("minor_version")
    # 0.20.2 adds the reclose margin of the thermostat: nothing learned yet.
    assert set(again["data"]) == set(data) | {
        "reclose",
        "temperature_error",
        "guests",
        "probe_health",
        # 0.32.0: the outage of the tank probe in progress (none).
        "probe_backup",
    }
    if "reclose" not in data:
        assert again["data"]["reclose"] == {"samples": [], "last_rejection": None}
    if not data.get("reclose", {}).get("samples"):
        assert coordinator.reclose.margin == 3.0
    for key in set(data) - VOLATILE - {"tank", "settings"}:
        assert again["data"][key] == data[key], key
    # 0.26.0 adds one setting, with its default; the others are as saved.
    assert again["data"]["settings"] == {"guests_extra_people": 2.0} | data["settings"]
    assert again["data"]["guests"] == {
        "enabled": False,
        "until": None,
        "unusual_day": None,
    }

    # Calibrated and learned: UA (energy balance), cut-off, outlet gain,
    # demand profile.
    stored = data["tank"]
    assert model.as_dict()["ua"] == stored["ua"]
    assert model.as_dict()["cutoff_samples"] == stored["cutoff_samples"]
    assert model.outlet_calibration.as_dict() == stored["outlet_calibration"]
    assert model.outlet_calibration.calibrated
    assert len(coordinator.demand.observations) == len(data["demand"]["observations"])
    # ... the heater power, and the mains water temperature learned from the
    # probe on the inlet.
    assert model.as_dict()["heater_power_w"] == stored["heater_power_w"]
    assert model.as_dict()["heater_power_samples"] == stored["heater_power_samples"]
    assert coordinator.mains_sensor.as_dict() == data["mains_sensor"]
    if release == "compat_0_22_0_immersion":
        state = coordinator.data.tank
        assert len(state.cutoff_samples) == 20
        assert state.cutoff_temperature == pytest.approx(65.6, abs=0.3)
        assert state.ua_w_per_k == pytest.approx(0.996)
        assert state.heater_power_w == pytest.approx(stored["heater_power_w"])
        assert model.outlet_calibration.immersion
        assert coordinator.data.mains_source == "sensor"
        assert state.mains_temperature == pytest.approx(16.0, abs=0.3)

    # The same entities, unique IDs, device and services; only the entities
    # added since are new.
    names = _names(hass, entry)
    before = names_in_new_domain(_read("names.json", release))
    added = [item for item in names["entities"] if item not in before["entities"]]
    prefix = f"{config['entry_id']}_"
    keys = sorted(unique_id.removeprefix(prefix) for _, unique_id, _ in added)
    assert keys == sorted(NEW_ENTITIES_OF.get(release, NEW_ENTITIES))
    names["entities"] = [item for item in names["entities"] if item not in added]
    assert [item for item in names["services"] if item not in before["services"]] == (
        NEW_SERVICES
    )
    names["services"] = before["services"]
    assert names == before
