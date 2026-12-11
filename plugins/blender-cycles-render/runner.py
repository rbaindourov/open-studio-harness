"""Headless Blender Cycles studio renderer (`blender -b -Y --factory-startup --python-exit-code 1`)."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from studio_harness.sdk import PluginRunner, RunnerContext
from studio_harness.worker.gpu import resolve_blender_bin

_BLENDER_SCRIPT = r"""
import json, math, os, sys
import bpy

argv = sys.argv
cfg = json.loads(open(argv[argv.index("--") + 1], "r", encoding="utf-8").read())

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.samples = int(cfg.get("samples", 32))
scene.cycles.use_denoising = False
scene.render.resolution_x = int(cfg.get("width", 1024))
scene.render.resolution_y = int(cfg.get("height", 576))
scene.render.resolution_percentage = 100
scene.render.film_transparent = bool(cfg.get("transparent_bg", True))
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.filepath = cfg["output_png"]

# Prefer CUDA/OptiX GPU when present, clean CPU fallback otherwise
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "CUDA"
    prefs.get_devices()
    if any(d.type == "CUDA" for d in prefs.devices):
        for d in prefs.devices:
            d.use = (d.type == "CUDA")
        scene.cycles.device = "GPU"
    else:
        scene.cycles.device = "CPU"
except Exception:
    scene.cycles.device = "CPU"

mesh_path = cfg.get("mesh_path") or ""
if mesh_path and mesh_path.lower().endswith(".glb"):
    bpy.ops.import_scene.gltf(filepath=mesh_path)
elif mesh_path and mesh_path.lower().endswith(".blend"):
    bpy.ops.wm.open_mainfile(filepath=mesh_path)
    scene = bpy.context.scene
    scene.render.filepath = cfg["output_png"]
else:
    # Procedural metallic neon torus-knot calibration sculpture
    bpy.ops.mesh.primitive_monkey_add(size=1.8, location=(0, 0, 1.0))
    obj = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    mat = bpy.data.materials.new("StudioObsidianChrome")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.12, 0.78, 0.92, 1.0)
        bsdf.inputs["Metallic"].default_value = 0.85
        bsdf.inputs["Roughness"].default_value = 0.18
    obj.data.materials.append(mat)

# Three-point studio lighting
for name, loc, energy, col in [
    ("KeyLight", (4.0, -3.5, 4.5), 450.0, (0.95, 0.98, 1.0)),
    ("RimMagenta", (-4.0, 3.0, 3.0), 320.0, (1.0, 0.18, 0.48)),
    ("FillCyan", (-3.0, -3.0, 2.0), 180.0, (0.05, 0.85, 0.95)),
]:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.color = col
    ldata.size = 2.5
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    lobj.location = loc
    scene.collection.objects.link(lobj)

# Camera
cam_data = bpy.data.cameras.new("StudioCam")
cam_obj = bpy.data.objects.new("StudioCam", cam_data)
orbit_rad = math.radians(float(cfg.get("orbit_deg", 0)))
dist = 4.6
cam_obj.location = (math.sin(orbit_rad) * dist, -math.cos(orbit_rad) * dist, 1.7)
direction = (0.0 - cam_obj.location.x, 0.0 - cam_obj.location.y, 0.95 - cam_obj.location.z)
from mathutils import Vector
cam_obj.rotation_euler = Vector(direction).to_track_quat("-Z", "Y").to_euler()
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj

bpy.ops.render.render(write_still=True)
"""


class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        blender_bin, blender_ver = resolve_blender_bin()
        if not blender_bin:
            raise RuntimeError("Blender executable not found on this worker node.")

        out_png = ctx.output_dir / "cycles_studio_render.png"
        script_file = ctx.output_dir / "_cycles_render.py"
        cfg_file = ctx.output_dir / "_cycles_cfg.json"
        script_file.write_text(_BLENDER_SCRIPT, encoding="utf-8")

        mesh_path = ctx.input_files.get("mesh")
        cfg_data = {
            "width": int(inputs.get("width") or 1024),
            "height": int(inputs.get("height") or 576),
            "samples": int(inputs.get("samples") or 32),
            "transparent_bg": bool(inputs.get("transparent_bg", True)),
            "orbit_deg": float(ctx.director.get("orbit_deg") or 0),
            "mesh_path": str(mesh_path) if mesh_path else "",
            "output_png": str(out_png),
        }
        cfg_file.write_text(json.dumps(cfg_data, indent=2), encoding="utf-8")

        ctx.log(f"[blender-cycles] Rendering via {blender_ver or blender_bin} ({cfg_data['width']}x{cfg_data['height']}, {cfg_data['samples']} samples)")
        ctx.progress(0.25, "cycles_rendering")
        proc = subprocess.run(
            [
                blender_bin,
                "-b",
                "-Y",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "-P",
                str(script_file),
                "--",
                str(cfg_file),
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if proc.returncode != 0 or not out_png.is_file():
            raise RuntimeError(f"Blender Cycles failed (exit {proc.returncode}): {proc.stderr[-500:]}")

        ctx.progress(0.95, "packaging")
        return [ctx.artifact(out_png, kind="image", label=f"Cycles Render ({cfg_data['width']}x{cfg_data['height']})")]
