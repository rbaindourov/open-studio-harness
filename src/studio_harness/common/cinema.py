"""Higgsfield-style Cinema Studio Director presets: camera bodies, lenses, apertures, and motion."""

from __future__ import annotations

from typing import Any

CAMERA_BODIES: list[dict[str, str]] = [
    {"id": "none", "label": "Standard (No Camera Override)", "prompt": ""},
    {"id": "cinema_digital_8k", "label": "Modern Digital Cinema 8K", "prompt": "shot on large-format digital cinema camera, crisp dynamic range"},
    {"id": "film_35mm", "label": "35mm Cinema Film", "prompt": "shot on 35mm motion picture film, subtle organic grain, rich tonal curve"},
    {"id": "film_16mm", "label": "16mm Indie Film", "prompt": "shot on 16mm celluloid film, textured shadow detail, indie cinema color"},
    {"id": "vhs_dv", "label": "Retro DV / 90s Camcorder", "prompt": "captured on 1990s handheld DV camcorder, subtle chromatic aberration"},
    {"id": "imax_70mm", "label": "IMAX 70mm Epic", "prompt": "shot on 70mm large-format IMAX film, monumental depth and clarity"},
]

LENSES: list[dict[str, str]] = [
    {"id": "clean_prime", "label": "Clean Sharp Prime (50mm)", "prompt": "50mm prime lens, edge-to-edge sharpness"},
    {"id": "anamorphic", "label": "Vintage Anamorphic (2.39:1)", "prompt": "vintage anamorphic lens, subtle horizontal flare, oval bokeh"},
    {"id": "halation", "label": "Warm Halation Vintage (35mm)", "prompt": "vintage 35mm cinema lens, warm highlight halation"},
    {"id": "wide_24mm", "label": "Wide Architectural (24mm)", "prompt": "24mm wide-angle cinema lens, dramatic environmental scale"},
    {"id": "portrait_85mm", "label": "Portrait Telephoto (85mm)", "prompt": "85mm portrait telephoto lens, creamy subject separation"},
]

APERTURES: list[dict[str, str]] = [
    {"id": "f1.4", "label": "f/1.4 (Shallow Bokeh)", "prompt": "wide open f/1.4 shallow depth of field, creamy background bokeh"},
    {"id": "f2.8", "label": "f/2.8 (Cinematic Separation)", "prompt": "f/2.8 balanced cinematic depth of field"},
    {"id": "f5.6", "label": "f/5.6 (Editorial Sharp)", "prompt": "f/5.6 crisp editorial focus"},
    {"id": "f11", "label": "f/11 (Deep Focus)", "prompt": "f/11 deep focus from foreground to horizon"},
]

CAMERA_MOTIONS: list[dict[str, Any]] = [
    {"id": "static", "label": "Locked-Off Tripod", "prompt": "locked-off tripod composition", "orbit_deg": 0},
    {"id": "dolly_in", "label": "Slow Dolly-In", "prompt": "dramatic slow dolly-in push framing", "orbit_deg": 15},
    {"id": "crash_zoom", "label": "Crash Zoom", "prompt": "high-energy kinetic crash zoom perspective", "orbit_deg": 25},
    {"id": "orbit_360", "label": "360° Hero Orbit", "prompt": "360-degree hero turntable framing", "orbit_deg": 360},
    {"id": "fpv_drone", "label": "FPV Drone Dive", "prompt": "dynamic banked FPV drone aerial angle", "orbit_deg": 90},
    {"id": "crane_sweep", "label": "Crane Sweep", "prompt": "sweeping high-angle cinema crane shot", "orbit_deg": 60},
    {"id": "robot_arm", "label": "Bolt Robot Arm Arc", "prompt": "precision high-speed robot arm camera arc", "orbit_deg": 120},
    {"id": "handheld_noir", "label": "Handheld Noir Tracking", "prompt": "intimate handheld tracking frame", "orbit_deg": 30},
]

LIGHTING_VIBES: list[dict[str, str]] = [
    {"id": "auto", "label": "Prompt Default", "prompt": ""},
    {"id": "cyber_neon", "label": "Cyberpunk Neon Rain", "prompt": "rain-slicked midnight neon cyan and magenta rim lighting, volumetric mist"},
    {"id": "golden_editorial", "label": "Golden Hour Editorial", "prompt": "warm golden hour rim light, soft atmospheric shadows"},
    {"id": "chiaroscuro", "label": "Studio Chiaroscuro", "prompt": "high-contrast studio chiaroscuro key light, obsidian backdrop"},
    {"id": "anime_bloom", "label": "Starlight Anime Bloom", "prompt": "vibrant cel-lit anime studio illumination, crisp specular rim glow"},
    {"id": "scifi_lab", "label": "Clean Sci-Fi Volumetric", "prompt": "cool tungsten and cyan volumetric light shafts, brushed aluminum reflections"},
]


def _lookup(table: list[dict[str, Any]], item_id: str | None) -> dict[str, Any]:
    target = str(item_id or "").strip().lower()
    for row in table:
        if row["id"] == target:
            return row
    return table[0]


def get_cinema_presets() -> dict[str, Any]:
    return {
        "camera_bodies": CAMERA_BODIES,
        "lenses": LENSES,
        "apertures": APERTURES,
        "camera_motions": CAMERA_MOTIONS,
        "lighting_vibes": LIGHTING_VIBES,
    }


def compile_director_prompt(
    base_prompt: str,
    *,
    camera_body: str = "none",
    lens: str = "clean_prime",
    aperture: str = "f2.8",
    camera_motion: str = "static",
    lighting_vibe: str = "auto",
    character_trigger: str = "",
) -> dict[str, Any]:
    """Deterministically compile Cinema Director optical presets into an enriched prompt + metadata."""
    body = _lookup(CAMERA_BODIES, camera_body)
    lens_row = _lookup(LENSES, lens)
    ap_row = _lookup(APERTURES, aperture)
    mot_row = _lookup(CAMERA_MOTIONS, camera_motion)
    light_row = _lookup(LIGHTING_VIBES, lighting_vibe)

    parts: list[str] = []
    if character_trigger.strip():
        parts.append(character_trigger.strip())
    if base_prompt.strip():
        parts.append(base_prompt.strip())

    # Only append optical cues when the user opted into a Cinema Studio preset
    optics_active = any(
        [
            body["id"] != "none",
            light_row["id"] != "auto",
            mot_row["id"] != "static",
        ]
    )
    if optics_active:
        for fragment in (
            body["prompt"],
            lens_row["prompt"],
            ap_row["prompt"],
            mot_row["prompt"],
            light_row["prompt"],
        ):
            if fragment:
                parts.append(fragment)

    return {
        "compiled_prompt": ", ".join(parts),
        "optics_active": optics_active,
        "director": {
            "camera_body": body["id"],
            "lens": lens_row["id"],
            "aperture": ap_row["id"],
            "camera_motion": mot_row["id"],
            "orbit_deg": mot_row["orbit_deg"],
            "lighting_vibe": light_row["id"],
        },
    }
