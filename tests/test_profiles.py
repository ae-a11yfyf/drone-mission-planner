import json

import pytest
from pydantic import ValidationError

from backend.config import VEHICLE_PRESETS
from backend.models import DeviceProfile
from backend.profiles import ProfileError, ProfileStore


def profile(name="Mon 5 pouces GPS", **kw) -> DeviceProfile:
    return DeviceProfile.model_validate({"name": name, **kw})


def test_save_list_update_delete(tmp_path):
    store = ProfileStore(tmp_path / "sub" / "profiles.json")
    assert store.list() == []
    store.save(profile(weight_g=650, battery={"capacity_mah": 1800}))
    store.save(profile("Mon Aile Volante FPV", vehicle="fixedwing", fixed_wing={"stall_speed_ms": 8}))
    names = [p.name for p in store.list()]
    assert names == ["Mon 5 pouces GPS", "Mon Aile Volante FPV"]
    store.save(profile(weight_g=700))  # mise à jour, pas de doublon
    assert len(store.list()) == 2 and store.list()[0].weight_g == 700
    store.delete("Mon 5 pouces GPS")
    assert [p.name for p in store.list()] == ["Mon Aile Volante FPV"]
    with pytest.raises(ProfileError):
        store.delete("absent")


def test_corrupt_file_is_backed_up(tmp_path):
    path = tmp_path / "profiles.json"
    path.write_text("{not json", encoding="utf-8")
    store = ProfileStore(path)
    assert store.list() == []
    backups = list(tmp_path.glob("profiles.*.bak"))
    assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == "{not json"
    store.save(profile())
    assert json.loads(path.read_text(encoding="utf-8"))["Mon 5 pouces GPS"]["vehicle"] == "multirotor"
    path.write_text("[1, 2]", encoding="utf-8")  # 2e corruption : la 1re sauvegarde n'est pas écrasée
    assert store.list() == [] and len(list(tmp_path.glob("profiles.*.bak"))) == 2


def test_transient_read_error_never_destroys_profiles(tmp_path, monkeypatch):
    """Un verrou passager (antivirus, OneDrive) ne doit ni déplacer ni écraser le fichier."""
    from pathlib import Path
    path = tmp_path / "profiles.json"
    store = ProfileStore(path)
    store.save(profile("a"))
    original = Path.read_text

    def locked(self, *a, **kw):
        if self == path:
            raise PermissionError("fichier verrouillé")
        return original(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", locked)
    with pytest.raises(ProfileError, match="inaccessible"):
        store.save(profile("b"))
    monkeypatch.setattr(Path, "read_text", original)
    assert [p.name for p in store.list()] == ["a"] and not list(tmp_path.glob("*.bak"))


def test_invalid_entries_are_skipped(tmp_path):
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps({"bad": {"name": "bad", "weight_g": -5}, "ok": {"name": "ok"}}), encoding="utf-8")
    assert [p.name for p in ProfileStore(path).list()] == ["ok"]


def test_profile_limit(tmp_path, monkeypatch):
    import backend.profiles as mod
    monkeypatch.setattr(mod, "MAX_PROFILES", 2)
    store = ProfileStore(tmp_path / "p.json")
    store.save(profile("a"))
    store.save(profile("b"))
    with pytest.raises(ProfileError):
        store.save(profile("c"))


@pytest.mark.parametrize("bad", ["", "x" * 41, "../../etc/passwd", "a/b", "<script>"])
def test_profile_name_validation(bad):
    with pytest.raises(ValidationError):
        profile(bad)


def test_vehicle_presets_are_valid_models():
    from backend.models import BatteryParams
    for preset in VEHICLE_PRESETS.values():
        BatteryParams.model_validate(preset["battery"])
    fw, mr = VEHICLE_PRESETS["fixedwing"]["battery"], VEHICLE_PRESETS["multirotor"]["battery"]
    assert fw["avg_current_a"] < mr["avg_current_a"] and fw["capacity_mah"] > mr["capacity_mah"]
