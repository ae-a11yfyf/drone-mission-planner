"""
Conformité du fichier .mission avec le format lu par INAV Configurator (loadMissionFile) et mwp.

Il n'existe pas de XSD officiel : le validateur ci-dessous encode les règles du code de
chargement d'INAV Configurator (balises, attributs obligatoires, types, numérotation,
actions connues, drapeau 0xA5 = 165 sur le dernier item, cible de JUMP existante).
"""
import asyncio
import xml.etree.ElementTree as ET

import pytest

from backend.mission.altitude import resolve_mission
from backend.mission.export import MISSION_ITEM_ATTRS, inav_mission_xml
from backend.mission.inav_mapper import build_inav_items
from backend.models import Mission

# Actions acceptées par le firmware iNav (navigation.h) ; POSHOLD_UNLIM (2) n'existe pas.
ACTIONS = {"WAYPOINT", "POSHOLD_TIME", "RTH", "SET_POI", "JUMP", "SET_HEAD", "LAND"}
GEO_ACTIONS = {"WAYPOINT", "POSHOLD_TIME", "SET_POI", "LAND"}
JUMP_TARGETS = {"WAYPOINT", "POSHOLD_TIME", "LAND"}
INT16 = range(-32768, 32768)


def validate_inav_mission(text: str) -> list[ET.Element]:
    assert text.startswith('<?xml version="1.0" encoding="utf-8"?>')
    root = ET.fromstring(text.encode("utf-8"))  # lève ParseError si le XML est mal formé
    assert root.tag == "mission"
    assert set(child.tag for child in root) <= {"version", "mwp", "missionitem"}
    version = root.find("version")
    assert version is not None and version.get("value")
    mwp = root.find("mwp")
    for attr in ("cx", "cy", "home-x", "home-y", "zoom"):
        float(mwp.get(attr))

    items = root.findall("missionitem")
    assert items, "aucun missionitem"
    for idx, item in enumerate(items, start=1):
        assert set(item.attrib) == set(MISSION_ITEM_ATTRS), f"attributs inattendus : {item.attrib}"
        assert int(item.get("no")) == idx, "numérotation non continue depuis 1"
        action = item.get("action")
        assert action in ACTIONS, f"action inconnue {action}"
        lat, lon = float(item.get("lat")), float(item.get("lon"))
        assert -90 <= lat <= 90 and -180 <= lon <= 180
        if action in GEO_ACTIONS:
            assert (lat, lon) != (0.0, 0.0), f"item {idx} {action} sans position"
        int(item.get("alt"))  # mètres entiers (INAV Configurator : parseInt(alt) * 100)
        for p in ("parameter1", "parameter2", "parameter3"):
            assert int(item.get(p)) in INT16
        flag = int(item.get("flag"))
        assert flag == (165 if idx == len(items) else 0), "0xA5 uniquement sur le dernier item"
        if action == "JUMP":
            target = int(item.get("parameter1"))
            # règle d'armement iNav : cible ni adjacente ni égale au JUMP, et de type navigation
            assert 1 <= target < idx - 1 and items[target - 1].get("action") in JUMP_TARGETS
            assert int(item.get("parameter2")) >= -1
    return items


def build(mission: dict, flat_elevation) -> str:
    m = Mission.model_validate(mission)
    resolved = asyncio.run(resolve_mission(m, flat_elevation))
    return inav_mission_xml(build_inav_items(resolved), resolved)


BASE = {
    "home": {"lat": 48.8566, "lon": 2.3522},
    "waypoints": [
        {"lat": 48.857, "lon": 2.3525, "agl": 40},
        {"lat": 48.858, "lon": 2.354, "agl": 50, "hold_s": 20, "poi_id": "t"},
        {"lat": 48.859, "lon": 2.355, "agl": 45, "photo": True},
    ],
    "pois": [{"id": "t", "lat": 48.8585, "lon": 2.3545}],
}


@pytest.mark.parametrize("variant", [
    {},
    {"settings": {"end_action": "loiter"}},
    {"settings": {"end_action": "land", "inav_alt_mode": "amsl"}},
    {"settings": {"end_action": "rth", "land_after_rth": False, "repeat_count": 3}},
    {"vehicle": "fixedwing", "battery": {"speed_ms": 16}, "settings": {"end_action": "loiter", "repeat_count": 1}},
])
def test_exported_mission_is_valid(variant, flat_elevation):
    items = validate_inav_mission(build({**BASE, **variant}, flat_elevation))
    assert items[0].get("action") == "WAYPOINT"


def test_values_and_units(flat_elevation):
    items = validate_inav_mission(build(BASE, flat_elevation))
    by_action = [i.get("action") for i in items]
    assert by_action == ["WAYPOINT", "SET_POI", "POSHOLD_TIME", "SET_HEAD", "WAYPOINT", "RTH"]
    wp1 = items[0]
    assert wp1.get("lat") == "48.8570000" and wp1.get("alt") == "60"  # 40 m AGL + 20 m de marge
    assert wp1.get("parameter1") == "1000"  # 10 m/s par défaut = 1000 cm/s
    hold = items[2]
    assert hold.get("parameter1") == "20" and hold.get("parameter2") == "1000"
    assert items[4].get("parameter3") == "2"  # photo -> action utilisateur 1
    assert items[-1].get("parameter1") == "1" and items[-1].get("flag") == "165"


def test_special_characters_cannot_break_xml(flat_elevation):
    # Les identifiants de POI ne sont jamais écrits dans le XML ; le document reste bien formé.
    m = {**BASE, "pois": [{"id": "<&\">", "lat": 48.8585, "lon": 2.3545}],
         "waypoints": [{**BASE["waypoints"][0], "poi_id": "<&\">"}]}
    validate_inav_mission(build(m, flat_elevation))


def test_validator_rejects_broken_files():
    good = '<?xml version="1.0" encoding="utf-8"?>\n<mission><version value="1"/><mwp cx="0" cy="0" home-x="0" home-y="0" zoom="1"/>{}</mission>'
    item = '<missionitem no="{no}" action="{a}" lat="45" lon="5" alt="10" parameter1="0" parameter2="0" parameter3="0" flag="{f}"/>'
    validate_inav_mission(good.format(item.format(no=1, a="WAYPOINT", f=165)))
    with pytest.raises(AssertionError):
        validate_inav_mission(good.format(item.format(no=1, a="WAYPOINT", f=0)))  # pas de 0xA5
    with pytest.raises(AssertionError):
        validate_inav_mission(good.format(item.format(no=2, a="WAYPOINT", f=165)))  # numérotation
    with pytest.raises(AssertionError):
        validate_inav_mission(good.format(item.format(no=1, a="FLY", f=165)))  # action inconnue
    with pytest.raises(ET.ParseError):
        validate_inav_mission(good.format("<missionitem"))
