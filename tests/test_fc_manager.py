from types import SimpleNamespace

import pytest

from backend.fc import manager as manager_mod
from backend.fc.manager import FcError, FcManager
from backend.fc.ports import PortInfo, list_ports
from backend.mission.inav_mapper import InavAction, InavWaypoint
from tests.conftest import FakeInav


@pytest.fixture(autouse=True)
def fast_timeouts(monkeypatch):
    monkeypatch.setattr(manager_mod, "MSP_PROBE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(manager_mod, "MSP_TIMEOUT_S", 0.05)


def port(device, likely=True):
    return PortInfo(device, "desc", 0x0483 if likely else None, 0x5740 if likely else None, likely, "STM32" if likely else None)


def test_list_ports_sorts_likely_fc_first():
    raw = [SimpleNamespace(device="COM9", description="BT", vid=None, pid=None),
           SimpleNamespace(device="COM4", description="FC", vid=0x0483, pid=0x5740)]
    ports = list_ports(lambda: raw)
    assert [p.device for p in ports] == ["COM4", "COM9"]
    assert ports[0].likely_fc and ports[0].chip.startswith("STM32")
    assert ports[1].to_dict()["likely_fc"] is False


def test_auto_connect_skips_silent_port_and_reports_status():
    devices = {"COM3": FakeInav(silent=True), "COM4": FakeInav()}
    mgr = FcManager(serial_factory=devices.__getitem__, port_lister=lambda: [port("COM3"), port("COM4")])
    st = mgr.connect()
    assert st["connected"] and st["port"] == "COM4"
    assert st["identity"]["variant"] == "INAV" and st["gps"]["num_sat"] == 11
    assert devices["COM3"].closed
    assert mgr.status()["wp_info"]["max_waypoints"] == 120
    assert mgr.ports()[0]["device"] == "COM3"
    assert mgr.disconnect() == {"connected": False}
    assert devices["COM4"].closed


def test_connect_failures():
    with pytest.raises(FcError, match="Aucun port"):
        FcManager(port_lister=lambda: []).connect()
    mgr = FcManager(serial_factory=lambda d: FakeInav(silent=True), port_lister=lambda: [port("COM5", likely=False)])
    with pytest.raises(FcError, match="Aucune carte"):
        mgr.connect()


def test_upload_requires_connection_and_inav():
    items = [InavWaypoint(1, InavAction.WAYPOINT, 45.0, 5.0, 3000, flag=0xA5)]
    with pytest.raises(FcError, match="non connectée"):
        FcManager(port_lister=lambda: []).upload(items, True, True)
    mgr = FcManager(serial_factory=lambda d: FakeInav(variant=b"BTFL"), port_lister=lambda: [])
    mgr.connect("COM7")
    with pytest.raises(FcError, match="iNav"):
        mgr.upload(items, True, True)


def test_upload_success_and_link_loss():
    fc = FakeInav()
    mgr = FcManager(serial_factory=lambda d: fc, port_lister=lambda: [])
    mgr.connect("COM8")
    report = mgr.upload([InavWaypoint(1, InavAction.WAYPOINT, 45.0, 5.0, 3000, flag=0xA5)], True, True)
    assert report.saved and fc.saved
    fc.silent = True
    with pytest.raises(FcError, match="Liaison perdue"):
        mgr.status()
    assert mgr.status() == {"connected": False}
