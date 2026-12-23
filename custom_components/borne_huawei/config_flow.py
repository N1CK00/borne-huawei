"""Configuration : identifiants, captcha saisi par l'utilisateur, choix de la borne."""

from __future__ import annotations

import logging
import secrets
from typing import Any

from aiohttp import web
import voluptuous as vol

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import AuthError, CaptchaRequired, CloudError, FusionSolarClient
from .const import (
    CONF_CHARGER_DN,
    CONF_CHARGER_NAME,
    CONF_SUBDOMAIN,
    DOMAIN,
    SUBDOMAINS,
)

_LOGGER = logging.getLogger(__name__)
PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
IMAGES = f"{DOMAIN}_captcha"


class CaptchaView(HomeAssistantView):
    """Sert l'image du captcha sous une adresse aleatoire, le temps de la saisie."""

    url = "/api/borne_huawei/captcha/{token}"
    name = "api:borne_huawei:captcha"
    requires_auth = False

    async def get(self, request: web.Request, token: str) -> web.Response:
        image = request.app["hass"].data.get(IMAGES, {}).get(token)
        if image is None:
            return web.Response(status=404)
        return web.Response(
            body=image,
            content_type="image/jpeg" if image[:2] == b"\xff\xd8" else "image/png",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )


class BorneConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._client: FusionSolarClient | None = None
        self._token: str | None = None
        self._chargers: dict[str, str] = {}

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            self._data = dict(user_input)
            result, errors = await self._connect()
            if result:
                return result
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_USERNAME, default=self._data.get(CONF_USERNAME, vol.UNDEFINED)
                ): str,
                vol.Required(CONF_PASSWORD): PASSWORD,
                vol.Required(
                    CONF_SUBDOMAIN, default=self._data.get(CONF_SUBDOMAIN, "uni002eu5")
                ): vol.In(SUBDOMAINS),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data):
        self._data = dict(entry_data)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input.get(CONF_PASSWORD):
                self._data[CONF_PASSWORD] = user_input[CONF_PASSWORD]
            result, errors = await self._connect()
            if result:
                return result
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Optional(CONF_PASSWORD): PASSWORD}),
            errors=errors,
        )

    async def async_step_captcha(self, user_input=None):
        errors = {}
        if user_input is not None:
            result, errors = await self._connect(user_input["code"].strip())
            if result:
                return result
        return self._captcha_form(errors)

    def _captcha_form(self, errors):
        return self.async_show_form(
            step_id="captcha",
            data_schema=vol.Schema({vol.Required("code"): str}),
            errors=errors,
            description_placeholders={
                "image": f"![captcha](/api/borne_huawei/captcha/{self._token})"
            },
        )

    def _show_image(self, image: bytes) -> None:
        images = self.hass.data.setdefault(IMAGES, {})
        if not self.hass.data.get(f"{IMAGES}_view"):
            self.hass.http.register_view(CaptchaView())
            self.hass.data[f"{IMAGES}_view"] = True
        images.pop(self._token, None)
        self._token = secrets.token_urlsafe(24)
        images[self._token] = image

    async def _connect(self, code: str | None = None):
        """(etape suivante, erreurs)"""
        if code is None:
            self._client = FusionSolarClient(
                self._data[CONF_USERNAME],
                self._data[CONF_PASSWORD],
                self._data[CONF_SUBDOMAIN],
            )
        try:
            await self.hass.async_add_executor_job(self._client.login, code)
            self._chargers = await self.hass.async_add_executor_job(
                self._client.chargers
            )
        except CaptchaRequired as err:
            self._show_image(err.image)
            return self._captcha_form({"base": "wrong_code"} if err.wrong else {}), {}
        except AuthError:
            return (self.async_abort(reason="invalid_auth") if code else None), {
                "base": "invalid_auth"
            }
        except CloudError as err:
            _LOGGER.warning("Connexion a FusionSolar impossible : %s", err)
            return None, {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Erreur inattendue pendant la connexion")
            return None, {"base": "unknown"}
        self.async_remove()

        if self.source == SOURCE_REAUTH:
            entry = self._get_reauth_entry()
            self._hand_over(entry.unique_id)
            return self.async_update_reload_and_abort(entry, data=self._data), {}
        if not self._chargers:
            return self.async_abort(reason="no_charger"), {}
        if len(self._chargers) == 1:
            return await self._create(next(iter(self._chargers))), {}
        return await self.async_step_charger(), {}

    async def async_step_charger(self, user_input=None):
        if user_input is not None:
            return await self._create(user_input[CONF_CHARGER_DN])
        return self.async_show_form(
            step_id="charger",
            data_schema=vol.Schema(
                {vol.Required(CONF_CHARGER_DN): vol.In(self._chargers)}
            ),
        )

    async def _create(self, dn: str):
        await self.async_set_unique_id(dn)
        self._abort_if_unique_id_configured()
        self._hand_over(dn)
        return self.async_create_entry(
            title="Borne de recharge",
            data={
                **self._data,
                CONF_CHARGER_DN: dn,
                CONF_CHARGER_NAME: self._chargers[dn],
            },
        )

    def _hand_over(self, unique_id: str) -> None:
        self.hass.data.setdefault(f"{DOMAIN}_session", {})[unique_id] = self._client

    def async_remove(self) -> None:
        """Oublie l'image a la fin de la saisie, ou si la fenetre est fermee."""
        self.hass.data.get(IMAGES, {}).pop(self._token, None)
