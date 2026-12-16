"""Reinigungsmodus des eufy S1 Pro: eine Quelle fuer Auswahlfeld und Auftraege.

Warum es dieses Modul gibt: Der Roboter liefert den Modus (DPS 154) nicht bei
der regelmaessigen Statusabfrage, sondern nur als Meldung, wenn er sich
aendert. Nach einem Neustart von Home Assistant ist er deshalb unbekannt, bis
der Roboter von sich aus etwas meldet. Waehrend eines Auftrags meldet er
ausserdem die Werte dieses Auftrags, nicht die Grundeinstellung.

Der gewuenschte Modus wird darum in Home Assistant gefuehrt und dauerhaft
gespeichert (siehe __init__.py und coordinators.py). Was der Roboter meldet,
dient nur noch als Anzeige und als Startwert, solange nichts gespeichert ist.

Bewusst ohne Abhaengigkeit zu Home Assistant, damit es sich ohne laufende
Instanz testen laesst.
"""

from __future__ import annotations

from . import room_clean as rc

DPS_FAN = "9"
DPS_WATER = "10"
DPS_MODE = "154"
DPS_FAN_NAME = "158"

# Schluessel -> Anzeigename, fertiger DPS-154-Wert, Wassermenge (DPS 10), Wischen
MODES: dict[str, dict] = {
    "vacuum": {
        "name": "Vacuum Only",
        "dps154": "FAoKCgASABoAIgIIAhIGCAEQASAB",
        "dps10": None,
        "mop": False,
    },
    "mop_low": {
        "name": "Vacuum and Mop (Water Level: Low)",
        "dps154": "FAoKCgIIAhIAGgAiABIGCAEQASAB",
        "dps10": "low",
        "mop": True,
    },
    "mop_middle": {
        "name": "Vacuum and Mop (Water Level: Medium)",
        "dps154": "FgoMCgIIAhIAGgAiAggBEgYIARABIAE=",
        "dps10": "middle",
        "mop": True,
    },
    "mop_high": {
        "name": "Vacuum and Mop (Water Level: High)",
        "dps154": "FgoMCgIIAhIAGgAiAggCEgYIARABIAE=",
        "dps10": "high",
        "mop": True,
    },
}

_BY_NAME = {cfg["name"]: key for key, cfg in MODES.items()}
_BY_WATER = {"low": "mop_low", "middle": "mop_middle", "high": "mop_high"}


def names() -> list[str]:
    """Anzeigenamen in fester Reihenfolge."""
    return [cfg["name"] for cfg in MODES.values()]


def name_of(mode: str | None) -> str | None:
    cfg = MODES.get(mode or "")
    return cfg["name"] if cfg else None


def key_of(name: str | None) -> str | None:
    """Schluessel zu einem Anzeigenamen; ein Schluessel selbst geht auch."""
    if name in MODES:
        return name
    return _BY_NAME.get(name or "")


def mode_from_dps(data: dict | None) -> str | None:
    """Modus, den der Roboter zuletzt gemeldet hat. None = nicht bekannt.

    Gelesen wird nur, ob gewischt wird (DPS 154, Feld 1.1 gesetzt), dazu die
    Wassermenge aus DPS 10. Der ganze DPS-154-Wert taugt nicht zum Vergleich:
    er aendert sich auch mit anderen Einstellungen.
    """
    data = data or {}
    mopping = rc._mopping(str(data.get(DPS_MODE) or ""))
    if mopping is None:
        return None
    if not mopping:
        return "vacuum"
    water = data.get(DPS_WATER)
    return _BY_WATER.get(water if isinstance(water, str) else "", "mop_high")


def fan_from_dps(data: dict | None) -> int | None:
    """Saugstufe fuer den Auftrag. None = der Roboter hat noch nichts gemeldet.

    DPS 9 kommt mit jeder Statusabfrage; DPS 158 traegt denselben Wert als
    Klartext und dient als Ersatz.
    """
    data = data or {}
    for dps in (DPS_FAN, DPS_FAN_NAME):
        value = str(data.get(dps) or "").lower()
        if value in rc.FAN:
            return rc.FAN[value]
    return None


def timer_params(mode: str, fan: int) -> dict:
    """Parameter fuer room_clean.build_timer aus Modus und Saugstufe."""
    cfg = MODES[mode]
    return {
        "fan": int(fan),
        "water": rc.WATER.get(cfg["dps10"] or "", 0),
        "mop": bool(cfg["mop"]),
    }
