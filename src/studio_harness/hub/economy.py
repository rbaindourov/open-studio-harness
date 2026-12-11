"""MECHA (MCH) marketplace pricing, operator rake split, and payout manifest helpers."""

from __future__ import annotations

import json
from typing import Any

from ..common.config import EconomyConfig
from ..common.safety import sha256_bytes
from ..common.schemas import EconomySplit, TaskSpec


def quote_task_cost(
    task: TaskSpec,
    params: dict[str, Any],
    economy: EconomyConfig,
) -> EconomySplit:
    """
    Compute Higgsfield-style dynamic credit cost and exact operator / contributor MECHA split.
    Guarantees `operator_fee_tokens + contributor_reward_tokens == total_tokens` to 6 decimals.
    """
    base = float(task.pricing.base_credits)

    # Optional resolution multiplier (e.g. 1024x1024 = 1.048 MP)
    mp_cost = 0.0
    if task.pricing.per_megapixel_credits > 0:
        width = int(params.get("width") or 1024)
        height = int(params.get("height") or 1024)
        megapixels = max(0.25, (width * height) / 1_000_000.0)
        mp_cost = megapixels * float(task.pricing.per_megapixel_credits)

    # Optional diffusion step / render sample multiplier
    step_cost = 0.0
    if task.pricing.per_step_credits > 0:
        steps = int(params.get("steps") or params.get("samples") or 20)
        step_cost = max(1, steps) * float(task.pricing.per_step_credits)

    total_credits = round(max(0.0, base + mp_cost + step_cost), 4)
    rate = max(1e-6, float(economy.credits_per_token))
    total_tokens = round(total_credits / rate, 6)

    fee_bps = max(0, min(5000, int(economy.operator_fee_bps)))
    operator_fee = round((total_tokens * fee_bps) / 10_000.0, 6)
    contributor_reward = round(max(0.0, total_tokens - operator_fee), 6)

    return EconomySplit(
        total_credits=total_credits,
        token_symbol=economy.token_symbol,
        total_tokens=total_tokens,
        operator_fee_bps=fee_bps,
        operator_fee_tokens=operator_fee,
        contributor_reward_tokens=contributor_reward,
    )


def build_payout_manifest(
    *,
    batch_id: str,
    economy: EconomyConfig,
    recipients: list[dict[str, Any]],
) -> tuple[dict[str, Any], str]:
    """Build a deterministic payout manifest ready for offline / multisig EVM ERC-20 settlement."""
    decimals = int(economy.token_decimals)
    scale = 10**decimals
    lines: list[dict[str, Any]] = []
    total_tokens = 0.0
    for r in sorted(recipients, key=lambda x: (x["wallet_address"].lower(), x["node_id"])):
        amount = round(float(r["amount_mch"]), 6)
        if amount <= 0:
            continue
        amount_wei = int(round(amount * scale))
        total_tokens = round(total_tokens + amount, 6)
        lines.append(
            {
                "node_id": r["node_id"],
                "wallet_address": r["wallet_address"],
                "amount_tokens": amount,
                "amount_base_units": str(amount_wei),
            }
        )

    payload = {
        "schema": "open-studio-harness/payout-batch/v1",
        "batch_id": batch_id,
        "token": {
            "name": economy.token_name,
            "symbol": economy.token_symbol,
            "decimals": decimals,
            "contract": economy.token_contract,
            "chain_name": economy.chain_name,
            "chain_id": economy.chain_id,
        },
        "operator_treasury_wallet": economy.operator_treasury_wallet,
        "total_tokens": total_tokens,
        "recipient_count": len(lines),
        "recipients": lines,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return payload, sha256_bytes(canonical)
