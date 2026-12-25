"""CRC-16 des DJI-DUML-Protokolls, sichert Header und Frames der ride_rec-Dateien."""

from __future__ import annotations

INIT = 0x3692
POLY = 0x8408  # 0x1021 gespiegelt


def _table_entry(value: int) -> int:
    for _ in range(8):
        value = (value >> 1) ^ POLY if value & 1 else value >> 1
    return value


_TABLE = tuple(_table_entry(i) for i in range(256))


def duml_crc16(data: bytes) -> int:
    crc = INIT
    for byte in data:
        crc = (crc >> 8) ^ _TABLE[(crc ^ byte) & 0xFF]
    return crc
