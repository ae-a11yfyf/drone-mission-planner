"""Cohérence des guides intégrés avec le code (frontend/js/guide-content.js)."""
import re
from pathlib import Path

from backend.indoor.models import Calibration

GUIDE = (Path(__file__).resolve().parents[1] / "frontend" / "js" / "guide-content.js").read_text(encoding="utf-8")
CODE_BLOCKS = re.findall(r"code: '([^']*)'", GUIDE)


def test_every_tab_has_a_guide():
    for key in ("multirotor:", "fixedwing:", "indoor:"):
        assert key in GUIDE


def test_msp_override_mask_matches_sequencer_channels():
    """Le masque conseillé doit couvrir exactement les voies que le séquenceur commande (hors ANGLE, tenu par la radio)."""
    cal = Calibration()
    sticks = sum(1 << cal.channel_map.index(letter) for letter in "AETR")  # Roll, Pitch, Gaz, Lacet
    expected = sticks | (1 << (cal.arm_channel - 1))                      # + voie d'armement (AUX1)
    assert expected == 31
    assert f"set msp_override_channels_mask = {expected}" in GUIDE
    assert not (expected >> (cal.mode_channel - 1)) & 1  # la voie ANGLE reste à la radio


def test_copyable_commands_contain_no_invalid_settings():
    joined = "\n".join(CODE_BLOCKS)
    assert CODE_BLOCKS, "aucun bloc copiable trouvé"
    assert "feature MSP_OVERRIDE" not in joined  # n'existe pas dans Betaflight
    assert "nav_mc_vel_xy_max" not in joined  # n'existe pas dans iNav
    assert "msp_override_channels_mask = 47" not in joined  # 47 = manches + AUX2, pas AUX1


def test_inav_lengths_are_in_centimetres():
    radius = int(re.search(r"nav_fw_loiter_radius = (\d+)", GUIDE).group(1))
    assert 3000 <= radius <= 7500  # 30 à 75 m, en cm (plage conseillée par iNav)
    wp = int(re.search(r"nav_wp_radius = (\d+)", GUIDE).group(1))
    assert 100 <= wp <= 1000
