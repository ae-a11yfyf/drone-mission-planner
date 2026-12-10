"""
Garde-fous BLOQUANTS : si l'un d'eux échoue, aucune mission n'est exportée (.mission, .waypoints)
ni envoyée à la carte de vol. Source unique, utilisée par l'analyse (affichage) et par les routes.
"""
from __future__ import annotations

from ..models import Mission
from .altitude import ResolvedMission
from .fixedwing import FixedWingReport, analyze_fixed_wing, stall_problem
from .inav_mapper import MissionBuildError
from .profile import build_profile, segment_label


def _null_coordinates(mission: Mission) -> list[str]:
    named = ([("départ", mission.home)] if mission.home else []) \
        + [(f"P{i + 1}", w) for i, w in enumerate(mission.waypoints)] \
        + [(f"POI {i + 1}", p) for i, p in enumerate(mission.pois)]
    bad = [name for name, p in named if p.lat == 0 and p.lon == 0]
    return [f"Coordonnées nulles (0, 0) pour {', '.join(bad)} : position invalide."] if bad else []


def _steep(resolved: ResolvedMission, fw: FixedWingReport) -> list[str]:
    limits = resolved.mission.fixed_wing
    out = []
    for seg in sorted(fw.steep):
        slope = fw.slopes_deg[seg]
        what, limit = ("Montée", limits.max_climb_deg) if slope > 0 else ("Descente", limits.max_dive_deg)
        out.append(f"{what} trop raide pour l'aile sur le tronçon {segment_label(resolved, seg)} : "
                   f"{abs(slope):.0f}° > {limit:.0f}°.")
    return out


def flight_blockers(resolved: ResolvedMission, profile: dict | None = None,
                    fw: FixedWingReport | None = None) -> list[str]:
    mission = resolved.mission
    out: list[str] = []
    if not mission.waypoints:
        out.append("Mission vide : aucun point de passage.")
    if mission.home is None:
        out.append("Point de départ non défini : placez-le avec l'outil « Départ » "
                   "(les altitudes envoyées sont relatives au point de décollage).")
    out.extend(_null_coordinates(mission))
    if not resolved.terrain_available:
        out.append("Relief indisponible pour certains points : altitudes non fiables "
                   "(vérifiez la connexion Internet puis réessayez).")
    stall = stall_problem(mission)
    if stall:
        out.append(stall)
    if mission.is_fixed_wing:
        fw = fw or analyze_fixed_wing(resolved)
        out.extend(_steep(resolved, fw))
    profile = profile or build_profile(resolved, fw.steep if fw else frozenset())
    if profile["danger_segments"]:
        legs = ", ".join(segment_label(resolved, s) for s in profile["danger_segments"])
        out.append(f"Trajectoire sous la marge de sécurité ({mission.settings.safety_margin_m:.0f} m) "
                   f"sur le tronçon {legs} : relevez la hauteur des points concernés.")
    return out


def ensure_flyable(resolved: ResolvedMission) -> None:
    """À appeler avant tout export ou envoi : lève MissionBuildError au moindre garde-fou en échec."""
    blockers = flight_blockers(resolved)
    if blockers:
        raise MissionBuildError("Mission bloquée par sécurité — " + " ; ".join(blockers))
