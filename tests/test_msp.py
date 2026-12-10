import struct

import pytest

from backend.fc.inav_client import InavClient, to_record
from backend.fc.msp import (
    MspCommand,
    MspError,
    MspParser,
    MspTimeout,
    WaypointRecord,
    crc8_dvb_s2,
    encode_v1,
    encode_v2,
    unpack_api_version,
    unpack_fc_version,
    unpack_raw_gps,
    unpack_waypoint,
    unpack_wp_info,
)
from backend.fc.transport import MspTransport
from backend.mission.inav_mapper import InavAction, InavWaypoint, MissionBuildError
from tests.conftest import FakeInav, FastClock, encode_reply


def test_crc8_dvb_s2_check_value():
    assert crc8_dvb_s2(b"123456789") == 0xBC


def test_encode_v1_known_frames():
    assert encode_v1(MspCommand.API_VERSION) == b"$M<\x00\x01\x01"
    assert encode_v1(100) == b"$M<\x00dd"
    with pytest.raises(MspError):
        encode_v1(300)


def test_encode_v2_layout():
    frame = encode_v2(MspCommand.SET_WP, b"\x01\x02")
    assert frame[:3] == b"$X<"
    assert struct.unpack_from("<BHH", frame, 3) == (0, 209, 2)
    assert frame[-1] == crc8_dvb_s2(frame[3:-1])
    with pytest.raises(MspError):
        encode_v2(1, b"\x00" * 5000)


def test_parser_handles_garbage_split_and_both_versions():
    p = MspParser()
    v1_reply = b"$M>\x02\x14\xaa\xbb" + bytes([0x02 ^ 0x14 ^ 0xAA ^ 0xBB])
    data = b"noise$" + encode_reply(118, b"\x01\x02\x03") + b"xx" + v1_reply
    frames = p.feed(data[:7]) + p.feed(data[7:])
    assert [(f.version, f.command, f.payload) for f in frames] == [(2, 118, b"\x01\x02\x03"), (1, 0x14, b"\xaa\xbb")]


def test_parser_rejects_bad_checksum_and_flags_errors():
    p = MspParser()
    bad = bytearray(encode_reply(5, b"\x01"))
    bad[-1] ^= 0xFF
    assert p.feed(bytes(bad)) == []
    err = p.feed(encode_reply(7, error=True))
    assert err[0].is_error
    bad_v1 = b"$M>\x01\x05\x09\x00"
    assert p.feed(bad_v1) == []


def test_parser_incomplete_waits():
    p = MspParser()
    frame = encode_reply(20, b"\x00\x78\x01\x05")
    assert p.feed(frame[:5]) == []
    assert len(p.feed(frame[5:])) == 1


def test_payload_unpackers():
    rec = WaypointRecord(3, 1, 450_000_000, 50_000_000, 5000, 800, 0, 2, 0xA5)
    assert unpack_waypoint(rec.pack()) == rec
    assert len(rec.pack()) == 21
    info = unpack_wp_info(bytes([0, 120, 1, 7]))
    assert info.max_waypoints == 120 and info.mission_valid and info.waypoint_count == 7
    gps = unpack_raw_gps(struct.pack("<BBiihHHH", 2, 9, 452_000_000, 51_000_000, 300, 250, 1800, 150))
    assert gps.fix_label == "3D" and gps.num_sat == 9 and gps.lat == pytest.approx(45.2) and gps.hdop == 1.5
    assert unpack_raw_gps(struct.pack("<BBiihHH", 0, 0, 0, 0, 0, 0, 0)).hdop is None
    assert unpack_fc_version(bytes([7, 1, 2])) == "7.1.2"
    assert unpack_api_version(bytes([0, 2, 5])) == "2.5"
    for fn in (unpack_waypoint, unpack_wp_info, unpack_raw_gps, unpack_fc_version, unpack_api_version):
        with pytest.raises(MspError):
            fn(b"\x00")


def test_transport_timeout_and_refusal():
    t = MspTransport(FakeInav(silent=True), timeout_s=0.5, retries=2, clock=FastClock())
    with pytest.raises(MspTimeout):
        t.request(MspCommand.API_VERSION)
    t2 = MspTransport(FakeInav(), clock=FastClock())
    with pytest.raises(MspError, match="refusé"):
        t2.request(MspCommand.EEPROM_WRITE)  # commande non gérée par la FC simulée → réponse '!'


def items(n: int):
    return [InavWaypoint(i + 1, InavAction.WAYPOINT, 45 + i * 1e-4, 5.0, 5000, 800, 0, 0, 0xA5 if i == n - 1 else 0)
            for i in range(n)]


def test_client_identify_and_upload_roundtrip():
    fc = FakeInav()
    client = InavClient(MspTransport(fc, clock=FastClock()))
    ident = client.identify()
    assert ident.is_inav and ident.version == "7.1.2" and ident.to_dict()["is_inav"]
    report = client.upload(items(5), save=True, verify=True)
    assert report.sent == 5 and report.mismatches == () and report.saved
    assert report.fc_waypoint_count == 5 and report.fc_mission_valid
    assert fc.saved
    assert unpack_waypoint(fc.waypoints[1]) == to_record(items(5)[0])
    assert client.gps().num_sat == 11


def test_client_upload_detects_mismatch_and_skips_save():
    fc = FakeInav(corrupt_readback=True)
    report = InavClient(MspTransport(fc, clock=FastClock())).upload(items(2), save=True, verify=True)
    assert report.mismatches == (1, 2) and not report.saved and not fc.saved


class EchoPort(FakeInav):
    """Port qui renvoie en écho chaque trame émise (sans FC derrière)."""

    def write(self, data: bytes) -> int:
        self._out.extend(data)
        self.in_waiting = len(self._out)
        return len(data)


def test_transport_ignores_echoed_requests():
    t = MspTransport(EchoPort(), timeout_s=0.3, retries=1, clock=FastClock())
    with pytest.raises(MspTimeout):
        t.request(MspCommand.SET_WP, b"\x01" * 21)


def test_client_skips_save_when_fc_reports_invalid_mission():
    fc = FakeInav()
    bad = [InavWaypoint(1, InavAction.WAYPOINT, 45.0, 5.0, 3000)]  # pas de drapeau 0xA5 => invalide côté FC
    report = InavClient(MspTransport(fc, clock=FastClock())).upload(bad, save=True, verify=False)
    assert not report.fc_mission_valid and not report.saved and not fc.saved


def test_save_is_single_attempt():
    class SilentSave(FakeInav):
        """Ne répond jamais à MSP_WP_MISSION_SAVE (écriture flash trop lente)."""

        def __init__(self):
            super().__init__()
            self.save_requests = 0

        def write(self, data: bytes) -> int:
            if MspParser().feed(data)[0].command == MspCommand.WP_MISSION_SAVE:
                self.save_requests += 1
                return len(data)
            return super().write(data)

    fc = SilentSave()
    with pytest.raises(MspTimeout):
        InavClient(MspTransport(fc, clock=FastClock())).upload(items(1), save=True, verify=True)
    assert fc.save_requests == 1  # jamais de seconde écriture flash


def test_client_upload_respects_fc_capacity():
    client = InavClient(MspTransport(FakeInav(max_wp=3), clock=FastClock()))
    with pytest.raises(MissionBuildError):
        client.upload(items(4))
