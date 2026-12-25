"""Prüfsummen der Fahrtdateien: Abweichungen werden gemeldet, Messpunkte bleiben erhalten."""

from avinox.duml_crc import duml_crc16
from avinox.ride_rec import HEADER_CRC_OFFSET, HEADER_SIZE, parse_ride
from ridebuilder import frame, header, ride


def flip(data: bytes, pos: int) -> bytes:
    return data[:pos] + bytes([data[pos] ^ 0xFF]) + data[pos + 1 :]


def test_crc_known_value():
    # Unabhängig gerechnet: Startwert 0x3692, Polynom 0x8408, bitweise
    crc = 0x3692
    for byte in b"123456789":
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    assert duml_crc16(b"") == 0x3692
    assert duml_crc16(b"123456789") == crc


def test_valid_file_has_no_warnings():
    assert parse_ride(ride([{6: 1}, {6: 2}])).warnings == []


def test_bad_frame_crc_warns_once_and_keeps_samples():
    bad = flip(frame({6: 2}), -1 + len(frame({6: 2})))
    r = parse_ride(header(count=3) + frame({6: 1}) + bad + bad)
    assert len(r.samples) == 3
    assert len(r.warnings) == 1
    assert r.warnings[0].startswith("2 Frame(s) mit ungültiger Prüfsumme")
    assert f"Byte {HEADER_SIZE + len(frame({6: 1}))}" in r.warnings[0]


def test_bad_header_crc_warns_and_reads():
    r = parse_ride(flip(ride([{6: 1}]), HEADER_CRC_OFFSET))
    assert len(r.samples) == 1
    assert r.warnings == ["Header hat eine ungültige Prüfsumme, trotzdem gelesen"]


def test_truncated_frame_after_bad_crc():
    good = frame({6: 1})
    r = parse_ride(header(count=2) + good + flip(good, len(good) - 1) + good[:-3])
    assert len(r.samples) == 2
    assert any("abgeschnitten" in w for w in r.warnings)
    assert any("ungültiger Prüfsumme" in w for w in r.warnings)
