"""Background removal runner using `rembg` when installed, or border-color alpha matte fallback."""

from __future__ import annotations

from typing import Any

from PIL import Image

from studio_harness.sdk import PluginRunner, RunnerContext


class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        src = ctx.input_files.get("image")
        if not src or not src.is_file():
            raise ValueError("rembg_remove_bg requires an uploaded or chained 'image' input.")

        ctx.log(f"[rembg] Isolating foreground subject from {src.name}")
        ctx.progress(0.3, "segmenting")

        out_path = ctx.output_dir / "cutout_rgba.png"
        try:
            from rembg import remove as rembg_remove  # type: ignore

            raw_out = rembg_remove(src.read_bytes())
            out_path.write_bytes(raw_out)
            ctx.log("[rembg] Completed neural U2Net segmentation.")
        except ImportError:
            # Deterministic border-chroma fallback for lightweight CPU workers / CI
            tol = max(5, min(120, int(inputs.get("tolerance") or 28)))
            img = Image.open(src).convert("RGBA")
            px = img.load()
            assert px is not None
            bg = px[0, 0]
            for y in range(img.height):
                for x in range(img.width):
                    r, g, b, a = px[x, y]
                    dist = abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2])
                    if dist < tol * 3:
                        px[x, y] = (r, g, b, 0)
            img.save(out_path, format="PNG")
            ctx.log("[rembg] Completed border-key alpha cutout (CPU fallback).")

        ctx.progress(0.95, "saving")
        return [ctx.artifact(out_path, kind="image", label="Transparent Cutout (RGBA PNG)")]
