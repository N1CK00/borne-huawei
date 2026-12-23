from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass as DC,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass as SC,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)

from . import plans as pl
from .const import SIG_GRID_MAX, SIG_POWER_LIMIT, SIG_PV_START, STATUS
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


_KW = {"device_class": DC.POWER, "native_unit_of_measurement": UnitOfPower.KILO_WATT}
_KWH = {
    "device_class": DC.ENERGY,
    "native_unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
    "state_class": SC.TOTAL_INCREASING,
}
_DIAG = EntityCategory.DIAGNOSTIC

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
        key="temperature",
        device_class=DC.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SC.MEASUREMENT,
        entity_category=_DIAG,
        value=_number("charger", 2101271),
    ),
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
