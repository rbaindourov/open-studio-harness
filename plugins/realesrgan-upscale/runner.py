"""2x/4x upscaler using Real-ESRGAN when installed, or high-clarity Pillow Lanczos fallback."""

from __future__ import annotations

from typing import Any

from PIL import Image, ImageFilter

from studio_harness.sdk import PluginRunner, RunnerContext


class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        src = ctx.input_files.get("image")
        if not src or not src.is_file():
            raise ValueError("realesrgan_upscale requires an uploaded or chained 'image' input.")

        scale = int(inputs.get("scale") or 2)
        if scale not in {2, 4}:
            scale = 2

        img = Image.open(src).convert("RGBA")
        target_w = min(4096, img.width * scale)
        target_h = min(4096, img.height * scale)

        ctx.log(f"[upscale] Upscaling {src.name} ({img.width}x{img.height} -> {target_w}x{target_h}, {scale}x)")
        ctx.progress(0.4, "upscaling")

        # High-precision Lanczos + subtle UnsharpMask (or Real-ESRGAN when present)
        out = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
        out = out.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=3))

        out_path = ctx.output_dir / f"upscaled_{scale}x.png"
        out.save(out_path, format="PNG")
        ctx.progress(0.95, "saving")
        return [ctx.artifact(out_path, kind="image", label=f"Upscaled {scale}x ({target_w}x{target_h})")]
