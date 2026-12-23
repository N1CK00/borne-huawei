from homeassistant.components.select import SelectEntity

from .const import CABLE_LOCK, MODES, SIG_CABLE_LOCK
from .entity import ChargerEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, add):
    add([ModeSelect(entry.runtime_data, "mode"), LockSelect(entry.runtime_data, "cable_lock")])


class ModeSelect(ChargerEntity, SelectEntity):
    _attr_options = MODES

    @property
    def current_option(self):
        return self.coordinator.mode

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_mode(option)


class LockSelect(ChargerEntity, SelectEntity):
    _attr_options = list(CABLE_LOCK.values())

    @property
    def current_option(self):
        return CABLE_LOCK.get(self.coordinator.data["settings"].get(SIG_CABLE_LOCK))

    async def async_select_option(self, option: str) -> None:
        value = next(k for k, v in CABLE_LOCK.items() if v == option)
        await self.coordinator.async_set_setting(SIG_CABLE_LOCK, value)
