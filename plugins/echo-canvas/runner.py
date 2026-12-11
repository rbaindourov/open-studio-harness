"""Deterministic CPU reference image & Cinema Studio storyboard renderer."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from PIL import Image, ImageDraw

from studio_harness.sdk import PluginRunner, RunnerContext


def _palette_from_seed(seed_text: str) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    palettes = [
        ((5, 10, 28), (5, 217, 232), (255, 42, 109)),
        ((14, 10, 32), (168, 85, 247), (56, 189, 248)),
        ((12, 16, 20), (255, 176, 0), (57, 255, 20)),
        ((18, 10, 22), (244, 63, 94), (251, 191, 36)),
        ((6, 18, 28), (16, 185, 129), (56, 189, 248)),
    ]
    return palettes[digest[0] % len(palettes)]


class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        w = max(256, min(2048, int(inputs.get("width") or 1024)))
        h = max(256, min(2048, int(inputs.get("height") or 576)))
        seed = int(inputs.get("seed") or 42)
        prompt = ctx.compiled_prompt or ctx.prompt or "Open Studio Harness"

        ctx.log(f"[echo-canvas] Synthesizing {w}x{h} frame (seed={seed}, task={ctx.task_id})")
        ctx.progress(0.2, "composing_scene")

        base_col, accent_a, accent_b = _palette_from_seed(f"{prompt}:{seed}:{ctx.task_id}")
        img = Image.new("RGB", (w, h), base_col)
        draw = ImageDraw.Draw(img, "RGBA")

        # Vertical cinematic gradient backdrop
        for y in range(0, h, 2):
            t = y / max(1, h - 1)
            r = int(base_col[0] * (1 - t * 0.4) + accent_a[0] * (t * 0.14))
            g = int(base_col[1] * (1 - t * 0.4) + accent_b[1] * (t * 0.10))
            b = int(base_col[2] * (1 - t * 0.3) + accent_a[2] * (t * 0.18))
            draw.line([(0, y), (w, y)], fill=(min(255, r), min(255, g), min(255, b), 255), width=2)

        ctx.progress(0.55, "rendering_optics")

        # Volumetric bokeh rings & architectural horizon grid
        horizon_y = int(h * 0.62)
        for i in range(1, 9):
            gy = horizon_y + int(((i / 8.0) ** 1.7) * (h - horizon_y))
            draw.line([(0, gy), (w, gy)], fill=(accent_a[0], accent_a[1], accent_a[2], 70), width=1)
        for j in range(-6, 7):
            x_top = int(w * 0.5 + j * (w * 0.04))
            x_bot = int(w * 0.5 + j * (w * 0.18))
            draw.line([(x_top, horizon_y), (x_bot, h)], fill=(accent_b[0], accent_b[1], accent_b[2], 65), width=1)

        # Glowing geometric focal monoliths driven deterministically by seed
        for k in range(5):
            ang = (seed * 0.37 + k * 1.25)
            cx = int(w * (0.2 + 0.15 * k + 0.04 * math.sin(ang)))
            cy = int(h * (0.36 + 0.08 * math.cos(ang)))
            rad = int(min(w, h) * (0.06 + (k % 3) * 0.035))
            col = accent_a if k % 2 == 0 else accent_b
            draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(col[0], col[1], col[2], 55), outline=(col[0], col[1], col[2], 190), width=2)

        # Cinema framing rule-of-thirds / anamorphic matte bars when cinema task
        if ctx.task_id == "echo_cinema_frame" or ctx.director.get("lens") == "anamorphic":
            bar_h = max(24, int(h * 0.09))
            draw.rectangle([0, 0, w, bar_h], fill=(2, 4, 10, 235))
            draw.rectangle([0, h - bar_h, w, h], fill=(2, 4, 10, 235))
            # Safe frame corner ticks
            m = 28
            for sx, sy, dx, dy in [
                (m, bar_h + 14, 24, 24),
                (w - m, bar_h + 14, -24, 24),
                (m, h - bar_h - 14, 24, -24),
                (w - m, h - bar_h - 14, -24, -24),
            ]:
                draw.line([(sx, sy), (sx + dx, sy)], fill=(255, 255, 255, 160), width=2)
                draw.line([(sx, sy), (sx, sy + dy)], fill=(255, 255, 255, 160), width=2)

        # Subtle info strip at bottom-left
        hud_text = f"{ctx.task_id.upper()} | {w}x{h} | SEED {seed}"
        if ctx.director.get("camera_motion"):
            hud_text += f" | CAM:{ctx.director['camera_motion'].upper()} {ctx.director.get('aperture', '')}"
        draw.rectangle([16, h - 38, min(w - 16, 16 + len(hud_text) * 7 + 20), h - 14], fill=(4, 8, 20, 195))
        draw.text((26, h - 32), hud_text, fill=(230, 245, 255, 255))

        out_img = ctx.output_dir / f"{ctx.task_id}_seed{seed}.png"
        img.save(out_img, format="PNG")
        meta_path = ctx.output_dir / "render_metadata.json"
        meta_path.write_text(
            json.dumps(
                {
                    "job_id": ctx.job_id,
                    "task_id": ctx.task_id,
                    "width": w,
                    "height": h,
                    "seed": seed,
                    "prompt": ctx.prompt,
                    "compiled_prompt": prompt,
                    "director": ctx.director,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        ctx.progress(0.95, "packaging")
        a1 = ctx.artifact(out_img, kind="image", label=f"{ctx.task_id} ({w}x{h})")
        a2 = ctx.artifact(meta_path, kind="data", label="Render Metadata")
        ctx.log(f"[echo-canvas] Saved {out_img.name} ({a1['size_bytes']} bytes)")
        return [a1, a2]
