"""SDXL Image-to-Image runner (pure .safetensors)."""

from __future__ import annotations

from typing import Any

from PIL import Image

from studio_harness.sdk import PluginRunner, RunnerContext


class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        import torch
        from diffusers import AutoPipelineForImage2Image

        src_path = ctx.input_files.get("image")
        if not src_path or not src_path.is_file():
            raise ValueError("sdxl_img2img requires an uploaded 'image' input.")

        init_img = Image.open(src_path).convert("RGB")
        strength = max(0.1, min(0.95, float(inputs.get("strength") or 0.55)))
        steps = max(4, min(60, int(inputs.get("steps") or 24)))
        seed = int(inputs.get("seed") or 42)

        ctx.log(f"[sd-img2img] Restyling {src_path.name} (strength={strength}, steps={steps})")
        ctx.progress(0.2, "loading_weights")
        pipe = AutoPipelineForImage2Image.from_pretrained(
            "stabilityai/stable-diffusion-xl-base-1.0",
            torch_dtype=torch.float16,
            variant="fp16",
            use_safetensors=True,
        ).to("cuda")
        pipe.enable_vae_slicing()

        gen = torch.Generator(device="cuda").manual_seed(seed)
        ctx.progress(0.45, "denoising")
        out_img = pipe(
            prompt=ctx.compiled_prompt or ctx.prompt,
            image=init_img,
            strength=strength,
            num_inference_steps=steps,
            generator=gen,
        ).images[0]

        out_path = ctx.output_dir / f"img2img_seed{seed}.png"
        out_img.save(out_path, format="PNG")
        ctx.progress(0.95, "saving")
        return [ctx.artifact(out_path, kind="image", label="SDXL Img2Img Result")]
