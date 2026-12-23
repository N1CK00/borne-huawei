"""Constantes de l'integration Borne Huawei."""

DOMAIN = "borne_huawei"
CONF_SUBDOMAIN = "subdomain"
CONF_CHARGER_DN = "charger_dn"
CONF_CHARGER_NAME = "charger_name"

SCAN_SECONDS = 60
MAX_BACKUPS = 20
MAX_SLOTS = 8
CARD_VERSION = "1.3.0"
CARD_URL = "/borne_huawei/carte.js"

SUBDOMAINS = [
    "uni001eu5", "uni002eu5", "uni003eu5", "uni004eu5", "uni005eu5",
    "region01eu5", "region02eu5", "region03eu5", "region04eu5", "region05eu5",
    "eu5",
]  # fmt: skip

MODE_NOW = "charge_now"
MODE_PV = "pv_surplus"
MODE_SCHEDULED = "scheduled"
MODES = [MODE_NOW, MODE_PV, MODE_SCHEDULED]

# Reglages lus ou ecrits sur le cloud (identifiants releves dans l'app Huawei).
SIG_POWER_LIMIT = 20001  # lecture seule : la baisser peut effacer les plannings
SIG_WORKING_MODE = 20002  # 0 = charge normale, 1 = priorite solaire
SIG_CABLE_LOCK = 20005
SIG_GRID_MAX = 20006
SIG_PV_START = 20007
SIG_DYNAMIC_POWER = 538976529
SIG_MAIN_BREAKER = 20012  # lecture seule : limite par phase, en amperes

WRITABLE = {
    SIG_WORKING_MODE: {"0", "1"},
    SIG_CABLE_LOCK: {"0", "1", "2"},
    SIG_DYNAMIC_POWER: {"0", "1"},
}

# Historique des charges : lu moins souvent que l'etat, il change peu.
HISTORY_DAYS = 180
HISTORY_SECONDS = 300
CHARGE_MODES = {0: "normal", 1: "pv"}

CABLE_LOCK = {"0": "always", "1": "while_charging", "2": "after_insert"}

STATUS = {
    "0": "no_car",
    "1": "standby",
    "2": "schedule_waiting",
    "3": "charging",
    "4": "finished",
    "5": "fault",
    "6": "order_waiting",
    "7": "upgrading",
    "8": "starting",
    "9": "alarm",
    "10": "pv_waiting",
    "11": "pv_charging",
    "12": "disabled",
    "-13": "disabled",
}
