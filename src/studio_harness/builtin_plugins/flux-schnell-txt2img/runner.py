"""FLUX.1-schnell Apache-2.0 4-step runner (pure .safetensors)."""

from __future__ import annotations

from typing import Any

from studio_harness.sdk import PluginRunner, RunnerContext


class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        import torch
        from diffusers import FluxPipeline

        width = int(inputs.get("width") or 1024)
        height = int(inputs.get("height") or 768)
        steps = max(1, min(8, int(inputs.get("steps") or 4)))
        seed = int(inputs.get("seed") or 77)

        ctx.log("[flux-schnell] Loading black-forest-labs/FLUX.1-schnell (bfloat16, safetensors)")
        ctx.progress(0.15, "loading_weights")
        pipe = FluxPipeline.from_pretrained(
            "black-forest-labs/FLUX.1-schnell",
            torch_dtype=torch.bfloat16,
            use_safetensors=True,
        )
        pipe.enable_model_cpu_offload()

        gen = torch.Generator(device="cpu").manual_seed(seed)
        ctx.progress(0.4, "denoising")
        image = pipe(
            prompt=ctx.compiled_prompt or ctx.prompt,
            width=width,
            height=height,
            num_inference_steps=steps,
            guidance_scale=0.0,
            generator=gen,
        ).images[0]

        out_path = ctx.output_dir / f"flux_schnell_seed{seed}.png"
        image.save(out_path, format="PNG")
        ctx.progress(0.95, "saving")
        return [ctx.artifact(out_path, kind="image", label=f"FLUX.1-schnell ({width}x{height})")]
