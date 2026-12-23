from homeassistant.components.button import ButtonEntity

from .entity import ChargerEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, add):
    add(CommandButton(entry.runtime_data, key) for key in ("start", "stop", "arm"))


class CommandButton(ChargerEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.coordinator.async_command(self._attr_translation_key)
