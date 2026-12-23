"""Lecture periodique et modifications de la borne."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any, Callable

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import plans as pl
from .api import AuthError, CaptchaRequired, CloudError, FusionSolarClient
from .const import (
    CONF_CHARGER_DN,
    DOMAIN,
    HISTORY_DAYS,
    HISTORY_SECONDS,
    MAX_BACKUPS,
    MODE_NOW,
    MODE_PV,
    MODE_SCHEDULED,
    SCAN_SECONDS,
    SIG_MAIN_BREAKER,
    SIG_POWER_LIMIT,
    SIG_WORKING_MODE,
    STATUS,
)

_LOGGER = logging.getLogger(__name__)
PV_STATUS = ("pv_waiting", "pv_charging")


def utc_offset() -> int:
    """Decalage local actuel, en minutes."""
    return int(dt_util.now().utcoffset().total_seconds() // 60)


class ChargerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: FusionSolarClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Borne Huawei",
            update_interval=timedelta(seconds=SCAN_SECONDS),
        )
        self.client = client
        self.dn: str = entry.data[CONF_CHARGER_DN]
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._memo: dict[str, Any] = {"backups": []}
        self._writing = asyncio.Lock()
        self._history: dict[str, Any] = {"total": None, "last": {}}
        self._history_due = 0.0

    async def async_load(self) -> None:
        self._memo = await self._store.async_load() or {"backups": []}
        if self._memo.get("format") != 2:
            # Avant la 1.1, annuler une modification en gardait aussi une copie.
            self._memo["format"] = 2
            self._memo["backups"] = []

    @property
    def backups(self) -> list[dict]:
        return self._memo["backups"]

    async def _run(self, func: Callable, *args) -> Any:
        return await self.hass.async_add_executor_job(func, *args)

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self._run(self.client.read, self.dn)
        except (AuthError, CaptchaRequired) as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CloudError as err:
            raise UpdateFailed(str(err)) from err

        # Les heures sont en UTC dans le cloud : au changement d'heure elles se
        # decalent en heure locale. On retient l'heure en vigueur a leur derniere
        # modification pour pouvoir le signaler (jamais de correction automatique).
        version = pl.version(data["plans"])
        if self._memo.get("version") != version:
            await self._remember(version)
        data["version"] = version
        data["drift"] = utc_offset() - self._memo["offset"]

        # L'historique est un plus : s'il echoue, l'etat de la borne reste valable.
        if self.hass.loop.time() >= self._history_due:
            self._history_due = self.hass.loop.time() + HISTORY_SECONDS
            try:
                self._history = await self._run(
                    self.client.history,
                    self.dn,
                    self.hass.config.time_zone,
                    HISTORY_DAYS,
                )
            except (CloudError, AttributeError, TypeError, ValueError) as err:
                _LOGGER.debug("Historique des charges indisponible : %s", err)
        data["history"] = self._history
        await self._watch_breaker(data["settings"].get(SIG_MAIN_BREAKER))
        return data

    async def _watch_breaker(self, value: str | None) -> None:
        """Previent si la limite par phase change : trop basse, elle bloque la charge."""
        try:
            now = float(value)
        except (TypeError, ValueError):
            return
        before = self._memo.get("breaker")
        if before == now:
            return
        self._memo["breaker"] = now
        await self._store.async_save(self._memo)
        if before is not None:
            _LOGGER.warning("Limite par phase passee de %g a %g A", before, now)
            persistent_notification.async_create(
                self.hass,
                f"La limite par phase est passée de {before:g} à {now:g} ampères. "
                "Si ce n'est pas toi qui l'as changée, corrige-la dans l'app "
                "FusionSolar : trop basse, elle bloque la charge ; trop haute, elle "
                "ne protège plus le fusible principal.",
                title="Borne de recharge",
                notification_id=f"{DOMAIN}_breaker",
            )

    async def _remember(self, version: str) -> None:
        self._memo["version"] = version
        self._memo["offset"] = utc_offset()
        await self._store.async_save(self._memo)

    # ---- modifications --------------------------------------------------
    async def _write(self, action: Callable) -> None:
        if self._writing.locked():
            raise HomeAssistantError("Une modification est déjà en cours")
        async with self._writing:
            try:
                await action()
            except pl.PlanError as err:
                raise HomeAssistantError(str(err)) from err
            except (AuthError, CaptchaRequired) as err:
                self.config_entry.async_start_reauth(self.hass)
                raise HomeAssistantError(
                    "FusionSolar demande de se reconnecter (Appareils et services)"
                ) from err
            except CloudError as err:
                raise HomeAssistantError(str(err)) from err
            finally:
                await self.async_refresh()

    async def _replace(
        self,
        change: Callable[[dict], tuple[list[dict], bool]],
        expected: str | None,
        keep_copy: bool = True,
    ) -> None:
        before = await self._run(self.client.read_plans, self.dn)
        if expected and pl.version(before["plans"]) != expected:
            raise pl.PlanError(
                "Les plannings ont changé entre-temps : recharge-les avant de modifier"
            )
        plans, on = change(before)
        if on == before["on"] and pl.signature(plans) == pl.signature(before["plans"]):
            return
        if not plans:
            raise pl.PlanError("Aucun planning : crée d'abord un créneau")
        changed = pl.signature(plans) != pl.signature(before["plans"])
        if keep_copy and changed and before["plans"]:
            self._memo["backups"] = (
                self.backups + [{"date": dt_util.now().isoformat(), **before}]
            )[-MAX_BACKUPS:]
            await self._store.async_save(self._memo)
        await self._run(self.client.write_plans, self.dn, before, plans, on)
        if changed:
            await self._remember(pl.version(plans))

    async def async_set_slots(
        self, slots: list[dict], on: bool | None, expected: str | None
    ) -> None:
        low = self.data["power_min"]
        high = float(self.data["settings"].get(SIG_POWER_LIMIT) or 11)

        def change(before: dict):
            new = pl.from_local(slots, before["plans"], utc_offset(), low, high)
            return new, before["on"] if on is None else on

        await self._write(lambda: self._replace(change, expected))

    async def async_restore(self) -> None:
        if not self.backups:
            raise HomeAssistantError("Aucune copie de plannings enregistrée")
        copy = self.backups[-1]

        async def action() -> None:
            # Seuls les creneaux sont annules, pas le mode de charge choisi depuis.
            await self._replace(
                lambda b: (copy["plans"], b["on"]), None, keep_copy=False
            )
            self._memo["backups"] = self.backups[:-1]
            await self._store.async_save(self._memo)

        await self._write(action)

    async def async_realign(self) -> None:
        drift = self.data["drift"]
        if not drift:
            raise HomeAssistantError("Les horaires sont déjà à l'heure")
        expected = self.data["version"]
        await self._write(
            lambda: self._replace(
                lambda b: (pl.shifted(b["plans"], -drift), b["on"]), expected
            )
        )

    async def async_set_mode(self, mode: str) -> None:
        async def action() -> None:
            if mode != MODE_SCHEDULED:
                await self._run(
                    self.client.set_setting,
                    self.dn,
                    SIG_WORKING_MODE,
                    "1" if mode == MODE_PV else "0",
                )
            if mode == MODE_SCHEDULED or self.data["on"]:
                await self._replace(
                    lambda b: (b["plans"], mode == MODE_SCHEDULED), None
                )
            if mode == MODE_SCHEDULED:
                await self._stop_forced_charge()
            else:
                await self._engage(mode)

        await self._write(action)

    async def _engage(self, mode: str) -> None:
        """Fait suivre le mode choisi par la borne, sans autre bouton a presser.

        Constate sur la borne : en surplus solaire elle reste en veille tant qu'on
        ne lui envoie pas « demarrer », qui la met alors en attente du soleil. En
        immediat elle part seule si elle attendait deja, sinon il faut la demarrer.
        L'etat a quelques secondes de retard : on exige deux lectures identiques.
        """
        goal = PV_STATUS if mode == MODE_PV else ("charging",)
        idle = ("standby", "finished", "order_waiting", "schedule_waiting")
        previous, started, stopped = None, False, False
        for _ in range(8):
            await asyncio.sleep(self.client.settle)
            data = await self._run(self.client.read, self.dn)
            status = STATUS.get(str(data["connector"].get(10004)))
            if status == previous:
                if status in goal:
                    return
                if status in idle and not started:
                    started = True
                    await self._run(self.client.command, self.dn, "start")
                    status = None
                elif status == "charging" and mode == MODE_PV and not stopped:
                    stopped = True
                    await self._run(self.client.command, self.dn, "stop")
                    status = None
                elif status not in (*idle, "charging", "starting", *PV_STATUS):
                    return  # pas de voiture, defaut, mise a jour...
            previous = status
        _LOGGER.info("La borne n'a pas encore suivi le mode %s", mode)

    async def _stop_forced_charge(self) -> None:
        """Arrete une charge « immediate » restee active dans un creneau solaire.

        Activer le planning ne coupe pas une charge deja lancee : elle continue a
        pleine puissance sur le reseau. Une fois arretee, la borne attend le soleil.
        Dans un creneau normal, la charge est voulue : on n'y touche pas.
        """
        data = await self._run(self.client.read, self.dn)
        now = dt_util.utcnow()
        if (
            STATUS.get(str(data["connector"].get(10004))) == "charging"
            and pl.mode_at(data["plans"], now.hour * 60 + now.minute) == "solaire"
        ):
            await self._run(self.client.command, self.dn, "stop")

    async def async_set_setting(self, signal: int, value: str) -> None:
        await self._write(
            lambda: self._run(self.client.set_setting, self.dn, signal, value)
        )

    async def async_command(self, action: str) -> None:
        await self._write(lambda: self._run(self.client.command, self.dn, action))

    @property
    def mode(self) -> str | None:
        if self.data["on"]:
            return MODE_SCHEDULED
        return {"0": MODE_NOW, "1": MODE_PV}.get(
            self.data["settings"].get(SIG_WORKING_MODE)
        )
