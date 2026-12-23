"""Conversion et controle des plannings (le cloud stocke les heures en UTC)."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from .const import MAX_SLOTS

DAY = 1440
ALL_DAYS = 127
MODE_TO_CLOUD = {"normale": 0, "solaire": 1}
CLOUD_TO_MODE = {v: k for k, v in MODE_TO_CLOUD.items()}
REQUIRED = (
    "startTime", "stopTime", "chargeMode", "repeatPeriod",
    "maxChargePower", "isValid", "isRepeat",
)  # fmt: skip


class PlanError(ValueError):
    """Planning refuse avant tout envoi."""


def to_minutes(value: str) -> int:
    try:
        hours, minutes = (int(x) for x in str(value).split(":")[:2])
    except ValueError as err:
        raise PlanError(f"Heure invalide : {value}") from err
    if not (0 <= hours < 24 and 0 <= minutes < 60):
        raise PlanError(f"Heure invalide : {value}")
    return hours * 60 + minutes


def to_hhmm(minutes: int) -> str:
    minutes %= DAY
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def shift(value: str, delta: int) -> str:
    return to_hhmm(to_minutes(value) + delta)


def signature(plans: list[dict]) -> list[str]:
    """Ce qui definit un planning, independamment de l'ordre et de 11 / 11.0."""
    return sorted(
        json.dumps(
            [
                p.get("startTime", "")[:5],
                p.get("stopTime", "")[:5],
                int(p.get("chargeMode", -1)),
                round(float(p.get("maxChargePower") or 0), 2),
                p.get("repeatPeriod"),
                bool(p.get("isRepeat")),
                bool(p.get("isValid")),
            ]
        )
        for p in plans
    )


def version(plans: list[dict]) -> str:
    return hashlib.sha256("|".join(signature(plans)).encode()).hexdigest()[:12]


def check_known(plans: list[dict]) -> None:
    """Refuse ce qu'on ne saurait pas renvoyer a l'identique."""
    for plan in plans:
        missing = [k for k in REQUIRED if k not in plan]
        if missing:
            raise PlanError(f"Planning incomplet dans le cloud ({', '.join(missing)})")
        if not plan["isRepeat"]:
            raise PlanError(
                "Un planning ponctuel existe : modifie-le dans l'app FusionSolar"
            )
        if plan["chargeMode"] not in CLOUD_TO_MODE:
            raise PlanError("Un planning utilise un mode inconnu")


def to_local(plans: list[dict], offset: int) -> list[dict[str, Any]]:
    """Plannings du cloud -> creneaux lisibles en heure locale."""
    out = []
    for index, plan in enumerate(plans):
        out.append(
            {
                "id": index,
                "debut": shift(plan["startTime"], offset),
                "fin": shift(plan["stopTime"], offset),
                "mode": CLOUD_TO_MODE.get(plan.get("chargeMode"), "inconnu"),
                "puissance": plan.get("maxChargePower"),
                "actif": bool(plan.get("isValid")),
                "tous_les_jours": plan.get("repeatPeriod") == ALL_DAYS,
            }
        )
    return sorted(out, key=lambda s: s["debut"])


def _minutes_covered(start: int, stop: int) -> set[int]:
    length = (stop - start) % DAY
    return {(start + i) % DAY for i in range(length + 1)}


def from_local(
    slots: list[dict], current: list[dict], offset: int, low: float, high: float
) -> list[dict]:
    """Creneaux saisis -> plannings du cloud, en gardant les champs existants."""
    if not slots:
        raise PlanError("Il faut garder au moins un créneau")
    if len(slots) > MAX_SLOTS:
        raise PlanError(f"{MAX_SLOTS} créneaux au maximum")

    items = []
    used: set[int] = set()
    for slot in slots:
        start, stop = to_minutes(slot["debut"]), to_minutes(slot["fin"])
        if start == stop:
            raise PlanError(f"Le créneau de {slot['debut']} a une durée nulle")
        if slot["mode"] not in MODE_TO_CLOUD:
            raise PlanError(f"Mode inconnu : {slot['mode']}")
        try:
            power = float(slot["puissance"])
        except (TypeError, ValueError) as err:
            raise PlanError("Puissance invalide") from err
        if not math.isfinite(power) or not low <= power <= high:
            raise PlanError(f"La puissance doit être entre {low:g} et {high:g} kW")
        index = slot.get("id")
        base: dict = {}
        if index is not None:
            if not 0 <= index < len(current) or index in used:
                raise PlanError("Créneau inconnu : recharge la page")
            used.add(index)
            base = current[index]
        items.append([start, stop, slot["mode"], round(power, 1), base])

    # 22:00 -> 22:00 est la facon naturelle d'ecrire deux creneaux qui se suivent ;
    # le cloud veut une minute d'ecart (21:00 puis 21:01), on l'ajoute.
    items.sort(key=lambda i: i[0])
    ends = {i[1] for i in items}
    if len(items) > 1:
        for item in items:
            if item[0] in ends:
                item[0] = (item[0] + 1) % DAY
                if item[0] == item[1]:
                    raise PlanError("Un créneau est trop court")

    seen: dict[tuple[int, int], None] = {}
    for start, stop, _mode, _power, base in items:
        days = base.get("repeatPeriod", ALL_DAYS)
        for minute in _minutes_covered(start, stop):
            for day in range(7):
                if days & (1 << day):
                    if (day, minute) in seen:
                        raise PlanError(
                            f"Deux créneaux se chevauchent vers {to_hhmm(minute)}"
                        )
                    seen[(day, minute)] = None

    out = []
    for start, stop, mode, power, base in items:
        days = base.get("repeatPeriod", ALL_DAYS)
        old_start = to_minutes(base["startTime"]) + offset if base else start
        crosses = not 0 <= start - offset < DAY or not 0 <= old_start < DAY
        if days != ALL_DAYS and crosses and old_start % DAY != start:
            raise PlanError(
                "Ce créneau ne vaut que certains jours et passe minuit en heure "
                "universelle : modifie-le dans l'app FusionSolar"
            )
        out.append(
            {
                "isValid": True,
                "isRepeat": True,
                "repeatPeriod": ALL_DAYS,
                "isNotify": False,
                **base,
                "startTime": to_hhmm(start - offset),
                "stopTime": to_hhmm(stop - offset),
                "chargeMode": MODE_TO_CLOUD[mode],
                "maxChargePower": power,
            }
        )
    return out


def mode_at(plans: list[dict], minute_utc: int) -> str | None:
    """Mode du creneau quotidien en cours, None s'il n'y en a pas ou s'il est incertain."""
    for plan in plans:
        if not plan.get("isValid") or plan.get("repeatPeriod") != ALL_DAYS:
            continue
        start, stop = to_minutes(plan["startTime"]), to_minutes(plan["stopTime"])
        if (minute_utc - start) % DAY <= (stop - start) % DAY:
            return CLOUD_TO_MODE.get(plan.get("chargeMode"))
    return None


def shifted(plans: list[dict], delta: int) -> list[dict]:
    """Decale tous les plannings de `delta` minutes (changement d'heure)."""
    if any(p.get("repeatPeriod") != ALL_DAYS for p in plans):
        raise PlanError(
            "Un créneau ne vaut que certains jours : recale-le dans l'app FusionSolar"
        )
    return [
        {
            **p,
            "startTime": shift(p["startTime"], delta),
            "stopTime": shift(p["stopTime"], delta),
        }
        for p in plans
    ]


def to_request(plan: dict) -> dict:
    """Ajoute les champs derives que l'app envoie avec chaque planning."""
    return {
        **plan,
        "calculatedStartTime": int(plan["startTime"][:5].replace(":", "")),
        "calculatedStopTime": int(plan["stopTime"][:5].replace(":", "")),
        "repeat": plan["isRepeat"],
        "valid": plan["isValid"],
    }
