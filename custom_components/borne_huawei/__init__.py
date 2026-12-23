"""Borne Huawei : pilotage de la borne et de ses plannings via FusionSolar."""

from __future__ import annotations

from pathlib import Path

import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .api import FusionSolarClient
from .const import CARD_URL, CARD_VERSION, CONF_SUBDOMAIN, DOMAIN
from .coordinator import ChargerCoordinator

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BUTTON, Platform.SELECT, Platform.SENSOR, Platform.SWITCH]

SLOT = vol.Schema(
    {
        vol.Optional("id"): vol.Any(None, vol.Coerce(int)),
        vol.Required("debut"): cv.string,
        vol.Required("fin"): cv.string,
        vol.Required("mode"): vol.In(["solaire", "normale"]),
        vol.Required("puissance"): vol.Coerce(float),
    }
)
SET_SCHEDULE = vol.Schema(
    {
        vol.Required("slots"): [SLOT],
        vol.Optional("enabled"): cv.boolean,
        vol.Optional("version"): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(Path(__file__).parent / "www/carte.js"), False)]
    )
    add_extra_js_url(hass, f"{CARD_URL}?v={CARD_VERSION}")

    def coordinator() -> ChargerCoordinator:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                return entry.runtime_data
        raise HomeAssistantError("La borne n'est pas connectée")

    async def set_schedule(call: ServiceCall) -> None:
        await coordinator().async_set_slots(
            call.data["slots"], call.data.get("enabled"), call.data.get("version")
        )

    async def restore(call: ServiceCall) -> None:
        await coordinator().async_restore()

    async def realign(call: ServiceCall) -> None:
        await coordinator().async_realign()

    empty = vol.Schema({})
    hass.services.async_register(DOMAIN, "set_schedule", set_schedule, SET_SCHEDULE)
    hass.services.async_register(DOMAIN, "restore_schedule", restore, empty)
    hass.services.async_register(DOMAIN, "realign_schedule", realign, empty)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # Apres une connexion manuelle (captcha), on reprend la session deja ouverte.
    client = hass.data.get(f"{DOMAIN}_session", {}).pop(entry.unique_id, None)
    if client is None:
        client = FusionSolarClient(
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
            entry.data[CONF_SUBDOMAIN],
        )
    coordinator = ChargerCoordinator(hass, entry, client)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
