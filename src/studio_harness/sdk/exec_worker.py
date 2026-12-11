"""Isolated subprocess entry point invoked by `run_plugin_subprocess`."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .runner import EVENT_PREFIX, RunnerContext, load_runner_class


def _emit(evt: dict[str, Any]) -> None:
    sys.stdout.write(EVENT_PREFIX + json.dumps(evt) + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        sys.stderr.write("Usage: python -m studio_harness.sdk.exec_worker <request.json>\n")
        return 2

    req_path = Path(args[0])
    req = json.loads(req_path.read_text(encoding="utf-8"))
    plugin_dir = Path(req["plugin_dir"])
    entrypoint = str(req["entrypoint"])
    output_dir = Path(req["output_dir"])
    result_path = Path(req["result_path"])

    input_files = {k: Path(v) for k, v in (req.get("input_files") or {}).items() if v}
    lora_dir = Path(req["lora_dir"]) if req.get("lora_dir") else None

    ctx = RunnerContext(
        job_id=str(req["job_id"]),
        task_id=str(req["task_id"]),
        prompt=str(req.get("prompt") or ""),
        compiled_prompt=str(req.get("compiled_prompt") or req.get("prompt") or ""),
        params=dict(req.get("params") or {}),
        director=dict(req.get("director") or {}),
        output_dir=output_dir,
        input_files=input_files,
        lora_dir=lora_dir,
        _emit=_emit,
    )

    runner_cls = load_runner_class(plugin_dir, entrypoint)
    runner = runner_cls()
    runner.setup(ctx)
    returned = runner.run(ctx, ctx.params)
    artifacts = returned if isinstance(returned, list) and returned else ctx._artifacts

    result_path.write_text(json.dumps({"ok": True, "artifacts": artifacts}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
