from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass as DC,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass as SC,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)

from . import plans as pl
from .const import CHARGE_MODES, SIG_GRID_MAX, SIG_MAIN_BREAKER, SIG_POWER_LIMIT, SIG_PV_START, STATUS
from .coordinator import utc_offset
from .entity import ChargerEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class Desc(SensorEntityDescription):
    value: Callable[[dict], Any]


def _number(group: str, signal: int):
    def read(data: dict):
        try:
            return float(data[group].get(signal))
        except (TypeError, ValueError):
            return None

    return read


def _last(field: str, convert: Callable[[Any], Any]):
    """Valeur de la derniere charge."""

    def read(data: dict):
        try:
            return convert(data["history"]["last"][field])
        except (KeyError, TypeError, ValueError):
            return None

    return read


def _moment(value: Any) -> datetime:
    return datetime.fromtimestamp(int(value), UTC)


_KW = {"device_class": DC.POWER, "native_unit_of_measurement": UnitOfPower.KILO_WATT}
_KWH = {
    "device_class": DC.ENERGY,
    "native_unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
    "state_class": SC.TOTAL_INCREASING,
}
_DIAG = EntityCategory.DIAGNOSTIC
_AMP = {
    "device_class": DC.CURRENT,
    "native_unit_of_measurement": UnitOfElectricCurrent.AMPERE,
    "state_class": SC.MEASUREMENT,
    "entity_category": _DIAG,
}

SENSORS = (
    Desc(
        key="status",
        device_class=DC.ENUM,
        options=sorted(set(STATUS.values())),
        value=lambda d: STATUS.get(str(d["connector"].get(10004))),
    ),
    Desc(key="power", state_class=SC.MEASUREMENT, value=_number("connector", 10013), **_KW),
    Desc(key="session_energy", value=_number("connector", 10035), **_KWH),
    Desc(
        key="session_duration",
        device_class=DC.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        value=_number("connector", 10036),
    ),
    Desc(key="total_energy", value=_number("charger", 10008), **_KWH),
    Desc(
        key="last_energy",
        device_class=DC.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value=_last("totalPower", float),
    ),
    Desc(
        key="last_duration",
        device_class=DC.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=_last("totalTime", float),
    ),
    Desc(key="last_start", device_class=DC.TIMESTAMP, value=_last("startTime", _moment)),
    Desc(key="last_end", device_class=DC.TIMESTAMP, value=_last("stopTime", _moment)),
    Desc(
        key="last_mode",
        device_class=DC.ENUM,
        options=list(CHARGE_MODES.values()),
        value=_last("chargeMode", lambda v: CHARGE_MODES.get(int(v))),
    ),
    Desc(key="charge_count", value=lambda d: d["history"]["total"]),
    Desc(
        key="cable",
        device_class=DC.ENUM,
        options=["locked", "unlocked"],
        value=lambda d: {"0": "locked", "1": "unlocked"}.get(
            str(d["connector"].get(10023))
        ),
    ),
    Desc(key="current_a", value=_number("connector", 10032), **_AMP),
    Desc(key="current_b", value=_number("connector", 10034), **_AMP),
    Desc(key="current_c", value=_number("connector", 10033), **_AMP),
    Desc(
        key="temperature",
        device_class=DC.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SC.MEASUREMENT,
        entity_category=_DIAG,
        value=_number("charger", 2101271),
    ),
    Desc(key="breaker", value=_number("settings", SIG_MAIN_BREAKER), **_AMP),
    Desc(key="power_limit", entity_category=_DIAG, value=_number("settings", SIG_POWER_LIMIT), **_KW),
    Desc(key="pv_start", entity_category=_DIAG, value=_number("settings", SIG_PV_START), **_KW),
    Desc(key="grid_max", entity_category=_DIAG, value=_number("settings", SIG_GRID_MAX), **_KW),
)


async def async_setup_entry(hass, entry, add):
    coordinator = entry.runtime_data
    add([ChargerSensor(coordinator, d) for d in SENSORS] + [PlansSensor(coordinator, "plans")])


class ChargerSensor(ChargerEntity, SensorEntity):
    entity_description: Desc

    def __init__(self, coordinator, description: Desc) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self):
        return self.entity_description.value(self.coordinator.data)


class PlansSensor(ChargerEntity, SensorEntity):
    """Nombre de creneaux ; le detail (heure locale) est lu par la carte."""

    @property
    def native_value(self):
        return len(self.coordinator.data["plans"])

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        backups = self.coordinator.backups
        return {
            "creneaux": pl.to_local(data["plans"], utc_offset()),
            "actif": data["on"],
            "version": data["version"],
            "decalage_minutes": data["drift"],
            "puissance_min": data["power_min"],
            "puissance_max": _number("settings", SIG_POWER_LIMIT)(data) or 11,
            "derniere_copie": backups[-1]["date"] if backups else None,
        }
