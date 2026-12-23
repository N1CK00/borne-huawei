"""Client FusionSolar reduit a la borne de recharge.

Derive de FusionSolarPlus (Jort van Schijndel, Matthias2703) et de FusionSolarPy
(Johannes Griss), licence GPL v3. Differences : un captcha n'est jamais envoye a
un tiers, il est remonte pour etre saisi par l'utilisateur ; seule la borne est lue.
"""

from __future__ import annotations

import base64
import logging
import os
import re
import threading
import time
from typing import Any
from urllib.parse import quote

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from . import plans as pl
from .const import (
    SIG_CABLE_LOCK,
    SIG_DYNAMIC_POWER,
    SIG_GRID_MAX,
    SIG_MAIN_BREAKER,
    SIG_POWER_LIMIT,
    SIG_PV_START,
    SIG_WORKING_MODE,
    WRITABLE,
)

_LOGGER = logging.getLogger(__name__)
TIMEOUT = (10, 30)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
)


class CloudError(Exception):
    """Le cloud ne repond pas comme attendu (souvent passager)."""


class AuthError(CloudError):
    """Identifiants ou serveur refuses."""


class CaptchaRequired(CloudError):
    """Une saisie humaine est demandee ; `image` contient le captcha."""

    def __init__(self, image: bytes, wrong: bool = False) -> None:
        super().__init__("FusionSolar demande un captcha")
        self.image = image
        self.wrong = wrong


class _Session(requests.Session):
    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", TIMEOUT)
        return super().request(*args, **kwargs)


def _encrypt(key: dict, password: str) -> str:
    public = serialization.load_pem_public_key(key["pubKey"].encode())
    text = quote(password)
    oaep = padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA384()),
        algorithm=hashes.SHA384(),
        label=None,
    )
    parts = [
        base64.b64encode(public.encrypt(text[i : i + 270].encode(), oaep)).decode()
        for i in range(0, max(len(text), 1), 270)
    ]
    return "00000001".join(parts) + key["version"]


class FusionSolarClient:
    """Toutes les methodes sont bloquantes : a lancer dans l'executeur."""

    settle = 3.0  # secondes entre deux relectures apres une ecriture

    def __init__(self, username: str, password: str, subdomain: str) -> None:
        self._user = username
        self._password = password
        self._sub = subdomain
        self._login_sub = re.sub(r"^(region\d\d|uni\d\d\d)", "", subdomain)
        self._lock = threading.RLock()
        self._session = _Session()
        self._stage: str | None = None
        self._ids: dict[str, tuple[int, int]] = {}

    # ---- transport ------------------------------------------------------
    def _url(self, path: str, login: bool = False) -> str:
        host = self._login_sub if login else self._sub
        return f"https://{host}.fusionsolar.huawei.com{path}"

    def _call(self, method: str, url: str, **kwargs) -> requests.Response:
        try:
            response = self._session.request(method, url, **kwargs)
            response.raise_for_status()
        except requests.RequestException as err:
            # Pas de repr de la requete ici : elle peut contenir des secrets.
            code = getattr(err.response, "status_code", None)
            raise CloudError(
                f"FusionSolar a répondu {code}" if code else "FusionSolar injoignable"
            ) from None
        return response

    def _json(self, method: str, url: str, **kwargs) -> Any:
        response = self._call(method, url, **kwargs)
        if not response.content:
            return None
        try:
            body = response.json()
        except ValueError:
            raise CloudError("Réponse illisible de FusionSolar") from None
        if isinstance(body, dict):
            if "exceptionId" in body:
                raise CloudError(f"Refus de FusionSolar : {body['exceptionId']}")
            if "code" in body and str(body["code"]) != "0":
                raise CloudError(
                    f"Refus de FusionSolar : {body.get('description') or body['code']}"
                )
        return body

    # ---- connexion ------------------------------------------------------
    def _captcha_wanted(self) -> bool:
        body = self._call("GET", self._url("/unisso/config", True)).json()
        return bool(body.get("showVerifyCode"))

    def _captcha(self, wrong: bool = False) -> CaptchaRequired:
        image = self._call(
            "GET",
            self._url("/unisso/verifycode", True),
            params={"timestamp": round(time.time() * 1000)},
        ).content
        return CaptchaRequired(image, wrong)

    def login(self, code: str | None = None) -> None:
        """Ouvre une session. Avec `code`, reprend la ou le captcha a ete demande."""
        with self._lock:
            if code is None:
                self._session = _Session()
                self._session.headers["User-Agent"] = USER_AGENT
                self._stage = "first"
            else:
                check = self._call(
                    "POST",
                    self._url("/unisso/preValidVerifycode", True),
                    data={"verifycode": code, "index": 0},
                )
                if check.text.strip() != "success":
                    raise self._captcha(wrong=True)

            if self._stage == "first":
                if code is None and self._captcha_wanted():
                    raise self._captcha()
                result = self._validate(code)
                code = None
                region = result.get("respMultiRegionName")
                if str(result.get("errorCode")) == "470":
                    if not region or len(region) < 2:
                        raise AuthError("Serveur FusionSolar inattendu")
                    if isinstance(region[1], str) and region[1].startswith("/"):
                        self._finish(region[1])
                    else:
                        self._stage = "region"
                elif result.get("errorMsg"):
                    self._refused(result["errorMsg"])
            if self._stage == "region":
                if code is None and self._captcha_wanted():
                    raise self._captcha()
                result = self._validate(code, self._region_name())
                region = result.get("respMultiRegionName") or []
                if len(region) > 1 and isinstance(region[1], str):
                    self._finish(region[1])
                else:
                    self._refused(result.get("errorMsg") or "connexion refusée")
            self._stage = None
            if not self._keep_alive():
                raise AuthError("Session refusée : vérifie le serveur (sous-domaine)")

    def _refused(self, message: str) -> None:
        if "verification code" in message.lower():
            raise self._captcha(wrong=True)
        raise AuthError(message)

    def _region_name(self) -> str:
        name = self._sub.removesuffix("eu5")
        if name.startswith("region") and name != "region05":
            name = f"region{int(name[6:]):03d}"
        return name

    def _validate(self, code: str | None, region: str | None = None) -> dict:
        key = self._call("GET", self._url("/unisso/pubkey", True)).json()
        body = {
            "organizationName": "",
            "username": self._user,
            "password": self._password,
        }
        if key.get("enableEncrypt"):
            path = "/unisso/v3/validateUser.action"
            params = {"timeStamp": key["timeStamp"], "nonce": os.urandom(16).hex()}
            body["password"] = _encrypt(key, self._password)
        else:
            path = "/unisso/v2/validateUser.action"
            params = {
                "decision": 1,
                "service": self._url(
                    "/unisess/v1/auth?service=/netecowebext/home/index.html#/LOGIN"
                ),
            }
        if region:
            body["multiRegionName"] = region
        if code:
            body["verifycode"] = code
        response = self._call("POST", self._url(path, True), params=params, json=body)
        try:
            return response.json()
        except ValueError:
            raise CloudError("Réponse de connexion illisible") from None

    def _finish(self, target: str) -> None:
        self._call("GET", self._url(target, True))

    def _keep_alive(self) -> bool:
        try:
            body = self._call("GET", self._url("/rest/dpcloud/auth/v1/keep-alive")).json()
        except ValueError:
            return False
        if body.get("code") != 0 or not body.get("payload"):
            return False
        self._session.headers["roarand"] = body["payload"]
        return True

    def _ready(self) -> None:
        try:
            alive = self._keep_alive()
        except CloudError as err:
            # Session expiree : 401/403. Les autres pannes ne relancent pas de connexion.
            if not re.search(r"40[13]$", str(err)):
                raise
            alive = False
        if not alive:
            self.login()

    # ---- borne ----------------------------------------------------------
    def chargers(self) -> dict[str, str]:
        """{dn: nom} des bornes du compte."""
        with self._lock:
            self._ready()
            company = self._json(
                "GET", self._url("/rest/neteco/web/organization/v2/company/current")
            )
            body = self._json(
                "GET",
                self._url("/rest/neteco/web/config/device/v1/device-list"),
                params={
                    "conditionParams.parentDn": company["data"]["moDn"],
                    "conditionParams.mocTypes": "60080",
                },
            )
            return {d["dn"]: d.get("name") or d["dn"] for d in body.get("data") or []}

    def _dn_ids(self, dn: str) -> tuple[int, int]:
        """(connecteur, borne)"""
        if dn not in self._ids:
            tree = self._json(
                "POST",
                self._url("/rest/dp/pvms/organization/v1/tree"),
                json={
                    "parentDn": dn,
                    "treeDepth": "device",
                    "pageParam": {"needPage": True},
                    "filterCond": {"nameType": "device", "mocIdInclude": [60081]},
                    "displayCond": {"self": False, "status": True},
                },
            )
            detail = self._json(
                "GET",
                self._url("/rest/pvms/web/device/v1/mo-details"),
                params={"dn": dn},
            )
            try:
                self._ids[dn] = (
                    int(tree["childList"][0]["elementId"]),
                    int(detail["data"]["mo"]["dnId"]),
                )
            except (KeyError, IndexError, TypeError, ValueError):
                raise CloudError("Borne introuvable sur FusionSolar") from None
        return self._ids[dn]

    def _plan(self, charger: int) -> dict:
        body = self._json(
            "GET",
            self._url("/rest/neteco/web/homemgr/v1/charger/plan/query-plan"),
            params={"dnId": charger},
        )
        if not isinstance(body, dict) or not isinstance(body.get("plans"), list):
            raise CloudError("Plannings illisibles")
        if "switchOn" not in body:
            if body["plans"]:
                raise CloudError("État du planning illisible")
            body["switchOn"] = 0
        return {
            "plans": body["plans"],
            "on": str(body["switchOn"]).lower() in ("1", "true"),
        }

    def _settings(self, dn_id: int, signals: list[int]) -> dict[int, dict]:
        body = self._json(
            "POST",
            self._url("/rest/neteco/web/homemgr/v1/device/get-config-info"),
            json={
                "conditions": [{"dnId": dn_id, "queryAll": False, "signals": signals}],
                "verbose": True,
            },
        )
        return {
            int(s["id"]): s
            for items in (body or {}).values()
            if isinstance(items, list)
            for s in items
            if s.get("id") is not None
        }

    def read(self, dn: str) -> dict:
        with self._lock:
            self._ready()
            connector, charger = self._dn_ids(dn)
            live = self._json(
                "POST",
                self._url("/rest/neteco/web/homemgr/v1/device/get-realtime-info"),
                json={
                    "conditions": [
                        {"dnId": str(connector), "queryAll": True},
                        {"dnId": str(charger), "queryAll": True},
                    ]
                },
            )

            def values(dn_id: int) -> dict[int, Any]:
                return {
                    int(s["id"]): s.get("value")
                    for s in (live or {}).get(str(dn_id)) or []
                    if s.get("value") not in (None, "", "-", "N/A")
                }

            settings = self._settings(
                connector,
                [SIG_WORKING_MODE, SIG_CABLE_LOCK, SIG_DYNAMIC_POWER]
                + [SIG_GRID_MAX, SIG_PV_START],
            )
            settings.update(
                self._settings(charger, [SIG_POWER_LIMIT, SIG_MAIN_BREAKER])
            )
            return {
                "connector": values(connector),
                "charger": values(charger),
                "settings": {k: str(s.get("value")) for k, s in settings.items()},
                "power_min": _range_min(settings.get(SIG_POWER_LIMIT)),
                **self._plan(charger),
            }

    def history(self, dn: str, time_zone: str, days: int) -> dict:
        """Nombre de charges et derniere charge qui a reellement delivre de l'energie."""
        now = int(time.time())
        with self._lock:
            self._ready()
            _, charger = self._dn_ids(dn)
            body = self._json(
                "POST",
                self._url("/rest/neteco/web/homemgr/v2/charger/list-charge-record"),
                json={
                    "timeZoneId": time_zone,
                    "pageNo": 1,
                    "pageSize": 20,
                    "dnId": charger,
                    "startTime": str(now - days * 86400),
                    "endTime": str(now),
                },
            )
        data = (body or {}).get("data") or {}
        records = data.get("records") or []
        last = next((r for r in records if float(r.get("totalPower") or 0) > 0), None)
        return {"total": data.get("total"), "last": last or {}}

    def set_setting(self, dn: str, signal: int, value: str) -> None:
        if value not in WRITABLE.get(signal, ()):
            raise CloudError("Réglage non autorisé")
        with self._lock:
            self._ready()
            connector, _ = self._dn_ids(dn)
            if self._settings(connector, [signal]).get(signal, {}).get("value") == value:
                return
            self._json(
                "POST",
                self._url("/rest/neteco/web/homemgr/v1/device/set-config-info"),
                json={
                    "changeValues": [{"id": str(signal), "value": value}],
                    "dnId": connector,
                },
            )
            for _ in range(5):
                time.sleep(self.settle)
                now = self._settings(connector, [signal]).get(signal, {})
                if str(now.get("value")) == value:
                    return
            raise CloudError("La borne n'a pas confirmé le réglage")

    def read_plans(self, dn: str) -> dict:
        """Deux lectures identiques exigees avant toute ecriture."""
        with self._lock:
            self._ready()
            _, charger = self._dn_ids(dn)
            first = self._plan(charger)
            time.sleep(self.settle / 3)
            second = self._plan(charger)
        if first["on"] != second["on"] or pl.signature(first["plans"]) != pl.signature(
            second["plans"]
        ):
            raise CloudError("Les plannings changent en ce moment, réessaie")
        pl.check_known(second["plans"])
        return second

    def write_plans(self, dn: str, before: dict, plans: list[dict], on: bool) -> None:
        """Remplace la liste, relit, et remet l'ancienne si le resultat differe."""
        if not plans:
            raise CloudError("Aucun planning à envoyer")
        with self._lock:
            self._ready()
            _, charger = self._dn_ids(dn)
            problem = "le résultat relu est différent"
            try:
                self._send_plans(charger, plans, on)
            except CloudError as err:
                problem = str(err)
            if self._plans_are(charger, plans, on):
                return
            _LOGGER.error("Plannings non confirmes (%s), retour arriere", problem)
            restored = False
            try:
                if self._plans_are(charger, before["plans"], before["on"], tries=1):
                    restored = True
                else:
                    self._send_plans(charger, before["plans"], before["on"])
                    restored = self._plans_are(charger, before["plans"], before["on"])
            except CloudError:
                pass
            raise CloudError(
                f"Modification refusée ({problem}). "
                + (
                    "Tes anciens plannings sont en place."
                    if restored
                    else "Vérifie tes plannings dans l'app FusionSolar : "
                    "le retour arrière n'a pas pu être confirmé."
                )
            )

    def _send_plans(self, charger: int, plans: list[dict], on: bool) -> None:
        self._json(
            "POST",
            self._url("/rest/neteco/web/homemgr/v1/charger/plan/config-plan"),
            json={
                "plans": [pl.to_request(p) for p in plans],
                "switchOn": 1 if on else 0,
                "accountId": "",
                "dnId": charger,
            },
        )

    def _plans_are(self, charger: int, plans: list[dict], on: bool, tries=4) -> bool:
        for _ in range(tries):
            time.sleep(self.settle)
            try:
                now = self._plan(charger)
            except CloudError:
                continue
            if now["on"] == on and pl.signature(now["plans"]) == pl.signature(plans):
                return True
        return False

    def command(self, dn: str, action: str) -> None:
        """start | stop | arm (« Planifier » dans l'app)"""
        path, payload = {
            "start": ("charge/start-charge", {"accountId": "", "gunNumber": 1}),
            "stop": (
                "charge/stop-charge",
                {"gunNumber": 1, "orderNumber": None, "serialNumber": None},
            ),
            "arm": (
                "auth/confirm-auth",
                {"accountId": "", "authType": 0, "gunNumber": 1},
            ),
        }[action]
        with self._lock:
            self._ready()
            _, charger = self._dn_ids(dn)
            self._json(
                "POST",
                self._url(f"/rest/neteco/web/homemgr/v1/charger/{path}"),
                json={**payload, "dnId": charger},
            )


def _range_min(signal: dict | None) -> float:
    try:
        return float(signal["ranges"][0]["minValue"])
    except (KeyError, IndexError, TypeError, ValueError):
        return 4.1
