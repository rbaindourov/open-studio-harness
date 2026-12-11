"""OpenAI-compatible local vLLM / Ollama prompt director plugin."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from studio_harness.sdk import PluginRunner, RunnerContext


class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        base_url = os.environ.get("STUDIO_LLM_BASE_URL", "").rstrip("/")
        if not base_url:
            raise RuntimeError("STUDIO_LLM_BASE_URL is not configured on this worker.")
        api_key = os.environ.get("STUDIO_LLM_API_KEY", "local")
        model = str(inputs.get("model") or os.environ.get("STUDIO_LLM_MODEL") or "Qwen/Qwen3-8B-AWQ")

        ctx.log(f"[llm-prompt] Calling {base_url}/chat/completions ({model})")
        ctx.progress(0.3, "rewriting_prompt")
        resp = httpx.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": "Rewrite the user's idea into a vivid, single-paragraph visual generation prompt with composition, materials, and lighting. Zero meta commentary.",
                    },
                    {"role": "user", "content": ctx.prompt},
                ],
                "temperature": 0.6,
                "max_tokens": 220,
            },
            timeout=45.0,
        )
        resp.raise_for_status()
        enhanced = resp.json()["choices"][0]["message"]["content"].strip()

        out_json = ctx.output_dir / "enhanced_prompt.json"
        out_json.write_text(
            json.dumps({"original_prompt": ctx.prompt, "enhanced_prompt": enhanced, "model": model}, indent=2),
            encoding="utf-8",
        )
        ctx.progress(0.95, "saving")
        return [ctx.artifact(out_json, kind="data", label="Enhanced Prompt JSON")]
