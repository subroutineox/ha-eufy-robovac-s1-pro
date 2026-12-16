"""Arbeitsstatus des eufy S1 Pro aus DPS 153 und Fehlercodes aus DPS 177.

DPS 153 ist eine laengenpraefixierte Protobuf-Nachricht (WorkStatus aus den
eufy-clean-Projekten):

    Feld 1  Modus            {1: 0 automatisch, 1 Raeume, 2 Zonen ...}
    Feld 2  Zustand          0 Bereitschaft, 1 Schlaf, 2 Stoerung, 3 laedt,
                             5 reinigt, 7 faehrt heim; diese Firmware meldet
                             zusaetzlich 9 fuer Arbeiten an der Station
    Feld 3  Laden            {1: 0 laeuft, 1 fertig}
    Feld 6  Reinigung        {1: 1 = pausiert}
    Feld 7  Moppwaesche      {1: 1 = pausiert, 2: 1 waschen, 2 trocknen}
    Feld 31 Absaugen

DPS 177 (ErrorCode): Feld 2 = aktuelle Fehlercodes, Feld 3 = Warnungen.

Der Roboter liefert beide Werte nur, wenn sie sich aendern - nicht mit der
regelmaessigen Statusabfrage. Nach einem Neustart von Home Assistant sind sie
unbekannt, bis er wieder etwas meldet.

Bewusst ohne Abhaengigkeit zu Home Assistant, damit es sich ohne laufende
Instanz testen laesst.
"""

from __future__ import annotations

import base64
import logging
from enum import Enum

logger = logging.getLogger(__name__)

STATE_FAULT = 2


class RobovacState(Enum):
    """Grobzustand des Roboters."""
    CLEANING = "cleaning"
    PAUSED = "paused"
    RETURNING = "returning"
    DOCKED = "docked"
    ERROR = "error"
    UNKNOWN = "unknown"


def _pb_varint(buf: bytes, i: int) -> tuple[int, int]:
    """Liest ein Protobuf-Varint ab Position i (Wert, neue Position)."""
    shift = 0
    result = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def _pb_fields(buf: bytes) -> dict[int, list]:
    """Zerlegt eine Protobuf-Nachricht in {Feldnummer: [Werte]} (Varint als int, LEN als bytes)."""
    fields: dict[int, list] = {}
    i = 0
    while i < len(buf):
        key, i = _pb_varint(buf, i)
        num, wire = key >> 3, key & 0x07
        if wire == 0:
            val, i = _pb_varint(buf, i)
        elif wire == 2:
            ln, i = _pb_varint(buf, i)
            if i + ln > len(buf):
                raise ValueError("length out of range")
            val = bytes(buf[i:i + ln])
            i += ln
        elif wire == 5:
            val = bytes(buf[i:i + 4])
            i += 4
        elif wire == 1:
            val = bytes(buf[i:i + 8])
            i += 8
        else:
            raise ValueError(f"unsupported wire type {wire}")
        fields.setdefault(num, []).append(val)
    return fields


def _message(decoded: bytes) -> dict[int, list] | None:
    """Felder der laengenpraefixierten Nachricht; None, wenn sie nicht lesbar ist."""
    try:
        length, start = _pb_varint(decoded, 0)
        if start + length > len(decoded):
            return None
        return _pb_fields(decoded[start:start + length])
    except (IndexError, ValueError, TypeError):
        return None


def _decode_fault(decoded: bytes) -> "tuple[RobovacState, str] | None":
    """Stoerung (Zustand 2), gleich in welchem Modus und mit welchen Zusaetzen.

    Typisch an der Station: Die Moppwaesche bricht ab, Reinigung und Waesche
    stehen auf pausiert, der Roboter wartet auf einen Eingriff. Ohne diese
    Pruefung fiel das als unbekanntes Muster auf "docked"/"idle" zurueck und
    blieb in Home Assistant unsichtbar.
    """
    f = _message(decoded)
    if f is None:
        return None
    state = f.get(2, [0])[0]
    if isinstance(state, int) and state == STATE_FAULT:
        return RobovacState.ERROR, "fault"
    return None


def _decode_dps153_room_mode(decoded: bytes) -> "tuple[RobovacState, str] | None":
    """Status bei Raum-/Zonenreinigung (Modus-Feld != 0), z. B. geplante Raumauftraege.

    Der aeltere Byte-Mustervergleich kennt nur Modus 0 ("0a 00") und meldete
    Raumauftraege deshalb faelschlich als DOCKED. Gibt None zurueck, wenn es
    kein Raum-Modus ist - dann entscheidet der bisherige Vergleich.
    """
    try:
        length, start = _pb_varint(decoded, 0)
        f = _pb_fields(decoded[start:start + length])
        mode_msg = f.get(1, [b""])[0]
        if not isinstance(mode_msg, bytes) or not mode_msg:
            return None
        if not _pb_fields(mode_msg).get(1, [0])[0]:
            return None
        state = f.get(2, [0])[0]
        task = f.get(6, [None])[0]
        task_f = _pb_fields(task) if task else {}
        if state == 5:
            if task_f.get(1, [0])[0] == 1:
                return RobovacState.PAUSED, "paused"
            return RobovacState.CLEANING, "cleaning"
        if state == 7:
            return RobovacState.RETURNING, "returning"
        if state == 9:
            if 31 in f:
                return RobovacState.DOCKED, "dust_collecting"
            if 7 in f:
                return RobovacState.DOCKED, "mop_washing"
            if task is not None:
                return RobovacState.DOCKED, "water_refilling"
            return RobovacState.DOCKED, "mop_drying" if 3 in f else "mop_operations"
        return None
    except (IndexError, ValueError, TypeError):
        return None


def decode_dps153_to_state(dps153_value) -> tuple[RobovacState, str]:
    """Zustand und Unterstatus aus DPS 153 (Base64-Text oder Bytes).

    Reihenfolge: Stoerung, dann Raum-/Zonenauftraege per Protobuf, dann der
    aeltere Vergleich einzelner Bytes fuer den automatischen Modus:
      reinigt    Byte1=0a Byte2=00 Byte3=10 Byte4=05
      pausiert   wie reinigt, zusaetzlich Byte6=02
      faehrt heim Byte1=10 Byte2=07 Byte3=42
      sonst an der Station
    """
    try:
        if isinstance(dps153_value, str):
            decoded = base64.b64decode(dps153_value)
        else:
            decoded = dps153_value

        fault = _decode_fault(decoded)
        if fault is not None:
            return fault

        room_mode = _decode_dps153_room_mode(decoded)
        if room_mode is not None:
            return room_mode

        if len(decoded) < 3:
            # Leere Nachricht (ein Byte): alle Felder auf Standard, kommt kurz
            # beim Andocken vor. Kein Grund fuer eine Warnung.
            logger.debug("dps153 too short to tell the state: %s bytes", len(decoded))
            return RobovacState.UNKNOWN, "unknown"

        byte1 = decoded[1]
        byte2 = decoded[2]

        hex_str = ' '.join([f"{b:02x}" for b in decoded])
        logger.debug("dps153 decoded: %s", hex_str)

        if byte1 == 0x0a and byte2 == 0x00:
            if len(decoded) >= 5:
                byte3 = decoded[3]
                byte4 = decoded[4]

                if byte3 == 0x10 and byte4 == 0x05:
                    if len(decoded) >= 7 and decoded[6] == 0x02:
                        return RobovacState.PAUSED, "paused"
                    else:
                        return RobovacState.CLEANING, "cleaning"

                elif byte3 == 0x10 and byte4 == 0x09:
                    substatus = _get_docked_substatus(decoded)
                    return RobovacState.DOCKED, substatus

        if byte1 == 0x10 and byte2 == 0x07:
            if len(decoded) >= 4 and decoded[3] == 0x42:
                return RobovacState.RETURNING, "returning"

        if byte1 == 0x10:
            substatus = _get_docked_substatus(decoded)
            return RobovacState.DOCKED, substatus

        logger.warning("Unknown dps153 pattern, defaulting to DOCKED: %s", hex_str)
        return RobovacState.DOCKED, "idle"

    except Exception as e:
        logger.error("Error decoding dps153: %s", e, exc_info=True)
        return RobovacState.UNKNOWN, "error"


def _get_docked_substatus(decoded: bytes) -> str:
    """Unterstatus an der Station aus dem aelteren Byte-Vergleich."""
    if len(decoded) < 3:
        return "unknown"

    byte1 = decoded[1]
    byte2 = decoded[2]

    if byte1 == 0x10:
        if byte2 == 0x03:
            if len(decoded) >= 5:
                if decoded[4] == 0x00:
                    return "charging"
                elif decoded[4] == 0x02:
                    return "fully_charged"
            return "charging"

        elif byte2 == 0x09:
            if len(decoded) >= 4:
                byte3 = decoded[3]

                if byte3 == 0xfa:
                    return "dust_collecting"
                elif byte3 == 0x1a:
                    return "mop_drying"
                elif byte3 == 0x3a:
                    return "mop_washing"

            return "mop_operations"

    if byte1 == 0x0a and byte2 == 0x00:
        if len(decoded) >= 5 and decoded[3] == 0x10 and decoded[4] == 0x09:
            if len(decoded) >= 12 and decoded[11] == 0x3a:
                return "mop_washing_pre"
            return "water_refilling"

    return "idle"


SUBSTATUS_DESCRIPTIONS = {
    "charging": "Charging",
    "fully_charged": "Fully Charged",
    "dust_collecting": "Collecting Dust",
    "water_refilling": "Refilling Water",
    "mop_washing_pre": "Pre-washing Mop",
    "mop_washing": "Washing Mop",
    "mop_drying": "Drying Mop",
    "mop_operations": "Mop Operations",
    "cleaning": "Cleaning",
    "paused": "Paused",
    "returning": "Returning to Dock",
    "idle": "Idle",
    "fault": "Fault",
    "unknown": "Unknown",
    "error": "Error",
}


def _uint_list(values: list) -> list[int]:
    """Wiederholtes uint32-Feld: gepackt (bytes) oder einzeln (int)."""
    out: list[int] = []
    for v in values:
        if isinstance(v, int):
            out.append(v)
            continue
        i = 0
        while i < len(v):
            n, i = _pb_varint(v, i)
            out.append(n)
    return out


def decode_error_codes(dps177_value) -> tuple[list[int], list[int]]:
    """(Fehlercodes, Warnungen) aus DPS 177. Leer, wenn nichts lesbar ist.

    Was die Zahlen bedeuten, zeigt nur die eufy-App; eine Tabelle dazu ist
    nicht bekannt.
    """
    try:
        if isinstance(dps177_value, str):
            decoded = base64.b64decode(dps177_value)
        else:
            decoded = dps177_value
        if not decoded:
            return [], []
        f = _message(decoded)
        if f is None:
            return [], []
        return _uint_list(f.get(2, [])), _uint_list(f.get(3, []))
    except Exception:  # noqa: BLE001 - Diagnosewert, darf nie stoeren
        return [], []
