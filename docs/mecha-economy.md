# MECHA (`MCH`) Contributor Economy & Payout Settlement

Open Studio Harness implements a 3-party compute marketplace inspired by Higgsfield's dynamic per-model credit system combined with decentralized contributor rewards:

1. **Creators Pay Credits:** Every task declares `base_credits`, `per_megapixel_credits`, and `per_step_credits` in `studio-plugin.toml`. Before dispatch, the hub atomically deducts and escrows the quoted credits (`entry_type = 'escrow_hold'`).
2. **Verified Execution & Atomic Split:** Once a node completes execution and all uploaded artifacts pass magic-byte + SHA-256 verification:
   - `operator_fee_mch = round(total_mch * operator_fee_bps / 10000, 6)` → credited to `operator:treasury`
   - `contributor_reward_mch = round(total_mch - operator_fee_mch, 6)` → credited to `nodes.pending_mch` for the executing node
3. **Zero-Risk Refunds:** If a node disconnects, times out past max lease retries, fails execution, or the user cancels before completion, 100% of escrowed credits return atomically to the creator (`entry_type = 'refund'`) and the failing node's reputation score decreases.
4. **Offline / Multisig ERC-20 Settlement:** Hot private keys are **never** stored on the hub. Operators run `POST /v1/economy/payouts/prepare` to sweep `pending_mch >= min_payout_tokens` into an immutable, SHA-256-hashed payout manifest (`amount_base_units` scaled by `10^18` for EVM `MECHAToken` / ERC-20 `Disperse`), sign the transfer offline/via multisig, and record the transaction hash via `POST /v1/economy/payouts/{batch_id}/confirm`.
