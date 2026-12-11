"""SDXL 1.0 text-to-image runner (pure .safetensors, optional LoRA fusion)."""

from __future__ import annotations

from typing import Any

from studio_harness.common.safety import resolve_jailed_path
from studio_harness.sdk import PluginRunner, RunnerContext


class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        import torch
        from diffusers import StableDiffusionXLPipeline

        width = int(inputs.get("width") or 1024)
        height = int(inputs.get("height") or 1024)
        steps = max(4, min(60, int(inputs.get("steps") or 24)))
        cfg = float(inputs.get("guidance_scale") or 7.0)
        seed = int(inputs.get("seed") or 42)
        neg = str(inputs.get("negative_prompt") or "")
        lora_fn = str(inputs.get("lora_filename") or "").strip()

        ctx.log("[sdxl-txt2img] Loading stabilityai/stable-diffusion-xl-base-1.0 (use_safetensors=True)")
        ctx.progress(0.15, "loading_weights")
        pipe = StableDiffusionXLPipeline.from_pretrained(
            "stabilityai/stable-diffusion-xl-base-1.0",
            torch_dtype=torch.float16,
            variant="fp16",
            use_safetensors=True,
        ).to("cuda")
        pipe.enable_vae_slicing()

        if lora_fn and ctx.lora_dir:
            lora_path = resolve_jailed_path(ctx.lora_dir, lora_fn)
            if lora_path.is_file():
                ctx.log(f"[sdxl-txt2img] Fusing LoRA weights: {lora_path.name}")
                pipe.load_lora_weights(str(lora_path.parent), weight_name=lora_path.name)

        gen = torch.Generator(device="cuda").manual_seed(seed)
        ctx.progress(0.35, "denoising")
        image = pipe(
            prompt=ctx.compiled_prompt or ctx.prompt,
            negative_prompt=neg,
            width=width,
            height=height,
            num_inference_steps=steps,
            guidance_scale=cfg,
            generator=gen,
        ).images[0]

        out_path = ctx.output_dir / f"sdxl_seed{seed}.png"
        image.save(out_path, format="PNG")
        ctx.progress(0.95, "saving")
        return [ctx.artifact(out_path, kind="image", label=f"SDXL 1.0 ({width}x{height})")]
