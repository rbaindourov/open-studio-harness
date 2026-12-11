# Plugin Authoring SDK

Create a directory `plugins/my-model/` containing `studio-plugin.toml` and `runner.py`:

```toml
[plugin]
id = "my-model"
version = "0.1.0"
name = "My Open-Weight Model"
license = "Apache-2.0"
entrypoint = "runner.py:Runner"

[[task]]
id = "my_model_txt2img"
kind = "txt2img"
name = "My Model"
studio = "image"
best_for = "Stylized concept art"

[task.requires]
gpu = true
vram_mb = 8000
capabilities = ["cuda", "diffusers"]

[task.pricing]
base_credits = 5.0
```

Implement `Runner(PluginRunner)` in `runner.py`:

```python
from studio_harness.sdk import PluginRunner, RunnerContext

class Runner(PluginRunner):
    def run(self, ctx: RunnerContext, inputs: dict) -> list[dict]:
        ctx.progress(0.5, "generating")
        out_path = ctx.output_dir / "result.png"
        # ... write PNG ...
        return [ctx.artifact(out_path, kind="image", label="Output")]
```

Validate with `studio plugins validate ./plugins/my-model`.
