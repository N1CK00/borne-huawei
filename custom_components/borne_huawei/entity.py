from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CHARGER_NAME, DOMAIN
from .coordinator import ChargerCoordinator


class ChargerEntity(CoordinatorEntity[ChargerCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: ChargerCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = key
        self._attr_unique_id = f"{coordinator.dn}_{key}"
        info = coordinator.data["charger"]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.dn)},
            name="Borne de recharge",
            manufacturer="Huawei",
            model=info.get(10007),
            sw_version=info.get(10001),
            serial_number=coordinator.config_entry.data.get(CONF_CHARGER_NAME),
        )
