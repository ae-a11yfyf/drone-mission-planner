"""Avertissements NON bloquants : {"level": "danger" | "warn", "text": ...}.

Les problèmes bloquants (relief, marge, décrochage, pentes, départ, coordonnées nulles) sont dans
safety.py ; l'analyse les ajoute en tête de liste avec "blocking": True.
"""
from __future__ import annotations

from ..config import MAX_LEGAL_HEIGHT_M, WP1_MAX_DISTANCE_M
from ..geo.geodesy import haversine_m
from .altitude import ResolvedMission
from .fixedwing import FixedWingReport

DANGER, WARN = "danger", "warn"


def _w(level: str, text: str) -> dict:
    return {"level": level, "text": text, "blocking": False}


def _height(resolved: ResolvedMission, profile: dict) -> list[dict]:
    too_high = [i + 1 for i, w in enumerate(resolved.waypoints) if w.height_m > MAX_LEGAL_HEIGHT_M]
    if too_high:
        return [_w(DANGER, f"Hauteur > {MAX_LEGAL_HEIGHT_M:.0f} m (limite catégorie ouverte) aux points {too_high}.")]
    if (profile["max_height_m"] or 0) > MAX_LEGAL_HEIGHT_M:
        return [_w(WARN, f"Hauteur sol jusqu'à {profile['max_height_m']:.0f} m entre deux points "
                         f"(limite {MAX_LEGAL_HEIGHT_M:.0f} m) : ajoutez des points intermédiaires.")]
    return []


def _takeoff(resolved: ResolvedMission) -> list[dict]:
    mission = resolved.mission
    if mission.home is None or not mission.waypoints:
        return []
    dist = haversine_m(resolved.home, mission.waypoints[0].as_tuple())
    if dist > WP1_MAX_DISTANCE_M:
        return [_w(WARN, f"Point 1 à {dist:.0f} m du départ (> {WP1_MAX_DISTANCE_M:.0f} m) : "
                         "transit à basse altitude juste après le décollage.")]
    return []


def _fixed_wing(resolved: ResolvedMission, fw: FixedWingReport) -> list[dict]:
    mission = resolved.mission
    out = []
    if fw.tight_turns:
        out.append(_w(WARN, f"Virage plus serré que le rayon mini ({fw.turn_radius_m:.0f} m) aux points "
                            f"{[i + 1 for i in fw.tight_turns]} : espacez les points ou réduisez la vitesse."))
    if fw.loiter_too_tight:
        out.append(_w(WARN, f"Rayon d'orbite {mission.fixed_wing.loiter_radius_m:.0f} m inférieur au rayon de "
                            f"virage mini ({fw.turn_radius_m:.0f} m)."))
    if any(w.poi_id for w in mission.waypoints):
        out.append(_w(WARN, "Aile volante : les POI (orientation du nez) sont ignorés par iNav."))
    if mission.settings.end_action == "land":
        out.append(_w(WARN, "Atterrissage auto en aile volante : nécessite l'autoland iNav (≥ 7) configuré."))
    return out


def build_warnings(resolved: ResolvedMission, profile: dict, battery: dict,
                   fw: FixedWingReport | None, inav_error: str | None) -> list[dict]:
    out = [*_height(resolved, profile), *_takeoff(resolved)]
    if fw is not None:
        out.extend(_fixed_wing(resolved, fw))
    if battery["alert"]:
        out.append(_w(DANGER, f"Batterie : retour au départ au-delà de {resolved.mission.battery.alert_ratio:.0%}."))
    if inav_error:
        out.append(_w(DANGER, inav_error))
    return out
