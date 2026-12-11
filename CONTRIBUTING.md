# Contributing to Open Studio Harness

We welcome contributions to the core hub/worker engine, reference open-weight model plugins, Cinema Studio presets, and settlement adapters.

## Development Setup

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[hub,worker,dev]"
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/mypy src
```

## Plugin Contributions

- Every plugin MUST include a valid `studio-plugin.toml` manifest passing `studio plugins validate <dir>`.
- Model weights MUST be pinned open-weight `.safetensors` archives (never `.ckpt`, `.pt`, or `.pkl`) and MUST declare their upstream license in `[plugin].license`.
- Do NOT commit model weight binaries, datasets, or secrets into Git.

## License

By contributing, you agree that your contributions will be licensed under the Apache License, Version 2.0.
