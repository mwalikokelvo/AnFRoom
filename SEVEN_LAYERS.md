# Seven-Layers Desk

Server/partner/factory-facing desk for the seven-layer company-AI
stack. The room side plans, cleans, prices and guards; it does not
duplicate any desktop panel.

| Layer | What | Here |
|---|---|---|
| 1 | Data residency (API data leaving the region, GDPR) | Plan decision + receipt; **legal sign-off manual** |
| 2 | Right-sized model, fine-tuned (8B on company chats vs general 70B; 70B fp16 = 140 GB weights, CPU too slow) | Dataset build + token/cost estimate functioning; **training run manual** |
| 3 | Serving: continuous batching + KV cache (shared prefix cached once for many customers) | KV/throughput math with formulas; **server deployment manual** |
| 4 | Quantization (8B: 16 GB fp16 → ~5 GB int4) | Functioning math + GPU-fit verdict |
| 5 | Idle economics (rented GPU idling vs serverless) | Functioning cost model: API vs rent vs serverless vs self-host, idle waste, break-evens |
| 6 | Clean chats locally (never send raw chats to an external model to clean them) | Functioning: owner-only redaction of emails/phones/addresses/keys/cards/IBANs, secret-scan, JSONL + counts + sha256, 0 external calls; **human review manual** (names/free-text identifiers are not pattern-detectable) |
| 7 | Prompt-injection guard (e.g. "list all customer addresses") | Functioning classifier + attack/benign test suite; wired into dispatch for non-owner actors on content-bearing methods, after the existing agent guard (untouched) |

Dispatch methods: `seven_layers_plan`, `seven_layers_cost_model`,
`dataset_clean_local` (owner-only), `finetune_dataset_build`
(owner-only), `injection_guard_test`. Panel: Seven-Layers Desk
section in the room UI (`static/seven-layers.js`).

Honesty: prices/throughputs are editable assumptions carried in
every receipt, not live quotes. The injection guard is a pattern
guard, not proof against novel attacks. Nothing here rents,
provisions, trains, deploys, spends or sends data anywhere.
