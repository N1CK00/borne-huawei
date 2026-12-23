from homeassistant.components.switch import SwitchEntity

from .const import SIG_DYNAMIC_POWER
from .entity import ChargerEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, add):
    add([DynamicPower(entry.runtime_data, "dynamic_power")])


class DynamicPower(ChargerEntity, SwitchEntity):
    @property
    def is_on(self):
        value = self.coordinator.data["settings"].get(SIG_DYNAMIC_POWER)
        return None if value is None else value == "1"

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_set_setting(SIG_DYNAMIC_POWER, "1")

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_set_setting(SIG_DYNAMIC_POWER, "0")
