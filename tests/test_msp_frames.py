"""
Vérification octet par octet des trames MSP réellement écrites sur le port série virtuel.

Trame MSP v1 : '$' 'M' '<' | taille (u8) | commande (u8) | payload | XOR(taille, commande, payload)
"""
import struct

import pytest

from backend.fc.inav_client import FwLoiterSettings, InavClient
from backend.fc.msp import MspCommand, encode
from backend.fc.transport import MspTransport
from backend.mission.inav_mapper import NAV_WP_FLAG_LAST, InavAction, InavWaypoint
from tests.conftest import FakeInav, FastClock


def xor(data: bytes) -> int:
    out = 0
    for b in data:
        out ^= b
    return out


def assert_valid_v1(frame: bytes) -> tuple[int, bytes]:
    """Valide intégralement une trame v1 et renvoie (commande, payload)."""
    assert frame[:3] == b"$M<", f"en-tête invalide : {frame[:3]!r}"
    size, command = frame[3], frame[4]
    assert len(frame) == 6 + size, "longueur totale ≠ 6 + taille"
    payload = frame[5:5 + size]
    assert frame[-1] == xor(frame[3:5 + size]), "somme de contrôle XOR invalide"
    return command, payload


def make_client(fc: FakeInav) -> InavClient:
    return InavClient(MspTransport(fc, clock=FastClock()))


MISSION = [
    InavWaypoint(1, InavAction.WAYPOINT, 45.1234567, 5.7654321, 5000, 1000, 0, 0),
    InavWaypoint(2, InavAction.POSHOLD_TIME, 45.2, 5.8, 6000, 15, 1000, 2),
    InavWaypoint(3, InavAction.JUMP, 0.0, 0.0, 0, 1, 2, 0),
    InavWaypoint(4, InavAction.RTH, 0.0, 0.0, 0, 1, 0, 0, NAV_WP_FLAG_LAST),
]


def test_set_wp_frame_exact_bytes():
    """Trame attendue construite à la main pour le WP 1 : chaque octet est vérifié."""
    fc = FakeInav()
    single = InavWaypoint(1, InavAction.WAYPOINT, 45.1234567, 5.7654321, 5000, 1000, 0, 0, NAV_WP_FLAG_LAST)
    make_client(fc).upload([single], save=False, verify=False)
    set_wp = [f for f in fc.raw_writes if f[4] == MspCommand.SET_WP]
    assert len(set_wp) == 1
    payload = (bytes([1, 1])                      # n° 1, action WAYPOINT
               + (451234567).to_bytes(4, "little", signed=True)   # lat × 1e7
               + (57654321).to_bytes(4, "little", signed=True)    # lon × 1e7
               + (5000).to_bytes(4, "little", signed=True)        # altitude 50 m = 5000 cm
               + (1000).to_bytes(2, "little", signed=True)        # p1 = 10 m/s = 1000 cm/s
               + (0).to_bytes(2, "little", signed=True)           # p2
               + (0).to_bytes(2, "little", signed=True)           # p3
               + bytes([0xA5]))                                    # flag dernier item
    expected = b"$M<" + bytes([21, 209]) + payload + bytes([xor(bytes([21, 209]) + payload)])
    assert set_wp[0] == expected


def test_every_frame_of_an_upload_is_valid_v1():
    fc = FakeInav()
    report = make_client(fc).upload(MISSION, save=True, verify=True)
    assert report.saved and report.mismatches == ()
    commands = [assert_valid_v1(frame)[0] for frame in fc.raw_writes]
    assert commands.count(MspCommand.SET_WP) == 4
    assert commands.count(MspCommand.WP) == 4  # relecture
    assert commands[-1] == MspCommand.WP_MISSION_SAVE
    # ordre : info FC, 4 × SET_WP, 4 × relecture, info FC, sauvegarde
    assert commands == [20, 209, 209, 209, 209, 118, 118, 118, 118, 20, 19]


def test_set_wp_payload_fields_decoded():
    fc = FakeInav()
    make_client(fc).upload(MISSION, save=False, verify=False)
    decoded = [struct.unpack("<BBiiihhhB", assert_valid_v1(f)[1]) for f in fc.raw_writes if f[4] == MspCommand.SET_WP]
    assert decoded[0] == (1, 1, 451234567, 57654321, 5000, 1000, 0, 0, 0)
    assert decoded[1] == (2, 3, 452000000, 58000000, 6000, 15, 1000, 2, 0)  # POSHOLD_TIME : 15 s, 10 m/s
    assert decoded[2] == (3, 6, 0, 0, 0, 1, 2, 0, 0)  # JUMP vers 1, 2 répétitions
    assert decoded[3] == (4, 4, 0, 0, 0, 1, 0, 0, 0xA5)  # RTH + atterrissage, flag final


def test_negative_int16_encoding():
    """SET_HEAD -1 doit être encodé en complément à deux (0xFFFF)."""
    fc = FakeInav()
    item = InavWaypoint(1, InavAction.SET_HEAD, 0, 0, 0, p1=-1, flag=NAV_WP_FLAG_LAST)
    make_client(fc).upload([item], save=False, verify=False)
    payload = assert_valid_v1(next(f for f in fc.raw_writes if f[4] == MspCommand.SET_WP))[1]
    assert payload[14:16] == b"\xff\xff"


def test_msp2_settings_use_v2_frames():
    """Les commandes > 255 (réglages MSP2) basculent automatiquement en MSP v2."""
    fc = FakeInav()
    report = make_client(fc).upload(MISSION, save=False, verify=False,
                                     fw_settings=FwLoiterSettings(radius_m=55, direction="ccw"))
    assert report.settings_applied == {"nav_fw_loiter_radius": 5500, "fw_loiter_direction": 1}
    assert fc.settings[b"nav_fw_loiter_radius"] == (5500).to_bytes(2, "little")
    assert fc.settings[b"fw_loiter_direction"] == b"\x01"
    v2 = [f for f in fc.raw_writes if f.startswith(b"$X<")]
    assert len(v2) == 4  # lecture + écriture × 2 réglages
    assert struct.unpack_from("<H", v2[1], 4)[0] == MspCommand.COMMON_SET_SETTING
    assert v2[1][8:8 + 21] == b"nav_fw_loiter_radius\x00"


def test_unknown_setting_is_refused():
    from backend.fc.msp import MspError
    with pytest.raises(MspError):
        make_client(FakeInav()).write_setting("not_a_setting", 1)


def test_encode_selects_version():
    assert encode(MspCommand.SET_WP, b"\x00" * 21).startswith(b"$M<")
    assert encode(MspCommand.SET_WP, b"\x00" * 21, prefer_v1=False).startswith(b"$X<")
    assert encode(MspCommand.COMMON_SETTING, b"x\x00").startswith(b"$X<")
    assert encode(1, b"\x00" * 300).startswith(b"$X<")  # charge > 254 octets
    assert encode(255).startswith(b"$X<")  # 255 réservé à l'encapsulation v2 en MSP v1
